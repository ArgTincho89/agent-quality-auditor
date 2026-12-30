import json
import logging
import os
import queue
import secrets
import threading
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
import tempfile
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from aqa_core.artifact_ingestion import (
    IngestionError,
    IngestionLimitError,
    IngestionLimits,
    archive_file_paths,
    canonical_archive_path,
    default_storage_root,
    ingest_zip,
)
from aqa_core.audit import build_audit_results
from aqa_api.report import render_audit_report
from aqa_core.bundle_inventory import infer_artifact
from aqa_core.behaviour import provider_status
from aqa_core.quality import quality_plan
from aqa_core.contracts import AgentPackage
from aqa_core.persistence import (
    AuditRunRepository,
    DuplicatePackageVersionError,
    ImmutablePackageVersionError,
    PackageRepository,
    create_session_factory,
)


class HealthResponse(BaseModel):
    status: Literal["ok"]


def package_response_data(package: AgentPackage) -> dict[str, object]:
    """Keep legacy null fields while omitting unassigned ingestion metadata."""
    payload = package.model_dump(mode="json")
    if payload.get("package_fingerprint") is None:
        payload.pop("package_fingerprint", None)
    for artifact in payload["artifacts"]:
        for field in ("sha256", "size_bytes", "storage_key"):
            if artifact.get(field) is None:
                artifact.pop(field, None)
    return payload


def package_json_response(package: AgentPackage, *, status_code: int = 200) -> JSONResponse:
    return JSONResponse(content=package_response_data(package), status_code=status_code)


def audit_run_response_data(record) -> dict[str, object]:
    created_at = record.created_at
    return {
        "run_id": record.run_id,
        "package_id": record.package_id,
        "version": record.version,
        "overall_state": record.overall_state,
        "overall_outcome": record.overall_outcome,
        "created_at": created_at.isoformat() if created_at is not None else None,
        **record.results_json,
    }


app = FastAPI(title="Agent Quality Auditor API")
session_factory = create_session_factory()
api_key_header = APIKeyHeader(name="X-AQA-API-Key", auto_error=False)


def get_database_session() -> Iterator[Session]:
    """Provide a request-scoped database session and roll back failed requests."""
    with session_factory() as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise


def require_catalog_api_key(
    api_key: Annotated[str | None, Depends(api_key_header)],
) -> None:
    """Protect local catalog routes with the configured shared API key."""
    expected_key = os.environ.get("AQA_API_TOKEN")
    if not expected_key:
        raise HTTPException(status_code=503, detail="Catalog API key is not configured.")
    if api_key is None or not secrets.compare_digest(
        api_key.encode("utf-8"), expected_key.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")


def require_zip_request(request: Request) -> IngestionLimits:
    """Validate the raw ZIP request headers and return the active ingestion limits."""
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/zip":
        raise HTTPException(status_code=415, detail="Content-Type must be application/zip.")
    try:
        limits = IngestionLimits.from_environment()
    except IngestionError as error:
        raise HTTPException(status_code=503, detail="Artifact ingestion configuration is invalid.") from error
    content_length = request.headers.get("content-length")
    if content_length is not None:
        if not content_length.isdecimal():
            raise HTTPException(status_code=400, detail="Invalid Content-Length header.")
        if int(content_length) > limits.max_compressed_bytes:
            raise HTTPException(status_code=413, detail="Compressed archive exceeds the request size limit.")
    return limits


async def stream_archive(request: Request, limits: IngestionLimits, archive) -> None:
    """Copy the request body into a size-capped temporary file."""
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > limits.max_compressed_bytes:
            raise HTTPException(status_code=413, detail="Compressed archive exceeds the request size limit.")
        archive.write(chunk)
    archive.seek(0)


def add_audit_run(session: Session, package: AgentPackage, progress=None, llm_consent: bool = False):
    """Run the static preflight for an ingested package and stage its record."""
    results = build_audit_results(package, default_storage_root(), progress, llm_consent=llm_consent)
    return AuditRunRepository(session).add(
        run_id=str(uuid4()),
        package_id=package.package_id,
        version=package.version,
        overall_state=str(results["overall_state"]),
        overall_outcome=str(results["overall_outcome"]),
        results=results,
    )


@app.get("/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    return HealthResponse(status="ok")


@app.post(
    "/packages",
    response_model=AgentPackage,
    status_code=201,
    dependencies=[Depends(require_catalog_api_key)],
)
def create_package(
    package: AgentPackage,
    session: Annotated[Session, Depends(get_database_session)],
) -> AgentPackage:
    if package.package_fingerprint is not None or any(
        artifact.sha256 is not None
        or artifact.size_bytes is not None
        or artifact.storage_key is not None
        for artifact in package.artifacts
    ):
        raise HTTPException(status_code=422, detail="Artifact content metadata is assigned by ingestion.")
    repository = PackageRepository(session)
    try:
        created = repository.add(package)
        session.commit()
    except DuplicatePackageVersionError as error:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="Package version already exists."
        ) from error
    return package_json_response(created, status_code=201)


@app.get(
    "/packages",
    response_model=list[AgentPackage],
    dependencies=[Depends(require_catalog_api_key)],
)
def list_packages(
    session: Annotated[Session, Depends(get_database_session)],
    limit: int = 50,
    offset: int = 0,
) -> list[AgentPackage]:
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=422, detail="Limit must be between 1 and 100.")
    if offset < 0:
        raise HTTPException(status_code=422, detail="Offset must be non-negative.")
    return JSONResponse(
        content=[
            package_response_data(package)
            for package in PackageRepository(session).list(limit=limit, offset=offset)
        ]
    )


@app.get(
    "/packages/{package_id}/versions",
    response_model=list[str],
    dependencies=[Depends(require_catalog_api_key)],
)
def list_package_versions(
    package_id: str,
    session: Annotated[Session, Depends(get_database_session)],
) -> list[str]:
    versions = PackageRepository(session).list_versions(package_id)
    if versions is None:
        raise HTTPException(status_code=404, detail="Package not found.")
    return versions


@app.get(
    "/packages/{package_id}/versions/{version}",
    response_model=AgentPackage,
    dependencies=[Depends(require_catalog_api_key)],
)
def get_package_version(
    package_id: str,
    version: str,
    session: Annotated[Session, Depends(get_database_session)],
) -> AgentPackage:
    package = PackageRepository(session).get(package_id, version)
    if package is None:
        raise HTTPException(status_code=404, detail="Package version not found.")
    return package_json_response(package)


@app.post(
    "/packages/{package_id}/versions/{version}/artifacts",
    response_model=AgentPackage,
    dependencies=[Depends(require_catalog_api_key)],
)
async def ingest_package_artifacts(
    package_id: str,
    version: str,
    request: Request,
    session: Annotated[Session, Depends(get_database_session)],
) -> AgentPackage:
    """Store opaque ZIP member bytes for a previously registered inventory."""
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/zip":
        raise HTTPException(status_code=415, detail="Content-Type must be application/zip.")

    repository = PackageRepository(session)
    package = repository.get(package_id, version)
    if package is None:
        raise HTTPException(status_code=404, detail="Package version not found.")
    if not package.artifacts:
        raise HTTPException(status_code=422, detail="Package artifact inventory must not be empty.")

    limits = require_zip_request(request)
    try:
        storage_root = default_storage_root()
        incoming_root = storage_root / ".incoming"
        incoming_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(mode="w+b", dir=incoming_root) as archive:
            await stream_archive(request, limits, archive)
            stored, fingerprint = ingest_zip(
                archive,
                [item.path for item in package.artifacts],
                storage_root,
                limits,
            )
    except IngestionLimitError as error:
        raise HTTPException(status_code=413, detail=str(error)) from error
    except IngestionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        raise HTTPException(status_code=503, detail="Artifact storage is unavailable.") from error

    stored_by_path = {item.path: item for item in stored}
    try:
        artifact_details = {
            item.path: (
                stored_by_path[canonical_archive_path(item.path)].sha256,
                stored_by_path[canonical_archive_path(item.path)].size_bytes,
                stored_by_path[canonical_archive_path(item.path)].storage_key,
            )
            for item in package.artifacts
        }
        ingested = repository.record_ingestion(package_id, version, fingerprint, artifact_details)
        if ingested is None:
            session.rollback()
            raise HTTPException(status_code=404, detail="Package version not found.")
        session.commit()
    except ImmutablePackageVersionError as error:
        session.rollback()
        raise HTTPException(status_code=409, detail="Package version already has different artifact bytes.") from error
    except ValueError as error:
        session.rollback()
        raise HTTPException(status_code=422, detail="Archive entries do not match the package inventory.") from error
    except SQLAlchemyError as error:
        session.rollback()
        raise HTTPException(status_code=503, detail="Artifact metadata could not be persisted.") from error
    return package_json_response(ingested)


@app.post(
    "/packages/{package_id}/versions/{version}/runs",
    status_code=201,
    dependencies=[Depends(require_catalog_api_key)],
)
def create_audit_run(
    package_id: str,
    version: str,
    session: Annotated[Session, Depends(get_database_session)],
) -> JSONResponse:
    package = PackageRepository(session).get(package_id, version)
    if package is None:
        raise HTTPException(status_code=404, detail="Package version not found.")
    if package.package_fingerprint is None:
        raise HTTPException(status_code=409, detail="Package version has not been ingested.")

    try:
        record = add_audit_run(session, package)
        session.commit()
    except SQLAlchemyError as error:
        session.rollback()
        raise HTTPException(status_code=503, detail="Audit run could not be persisted.") from error
    return JSONResponse(content=audit_run_response_data(record), status_code=201)


@app.get(
    "/runs/{run_id}",
    dependencies=[Depends(require_catalog_api_key)],
)
def get_audit_run(
    run_id: str,
    session: Annotated[Session, Depends(get_database_session)],
) -> JSONResponse:
    record = AuditRunRepository(session).get(run_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Audit run not found.")
    return JSONResponse(content=audit_run_response_data(record))


@app.get(
    "/runs/{run_id}/report",
    response_class=HTMLResponse,
    dependencies=[Depends(require_catalog_api_key)],
)
def get_audit_run_report(
    run_id: str,
    session: Annotated[Session, Depends(get_database_session)],
) -> HTMLResponse:
    record = AuditRunRepository(session).get(run_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Audit run not found.")
    return HTMLResponse(content=render_audit_report(audit_run_response_data(record)))


def bundle_http_error(error: Exception) -> HTTPException:
    """Map a failure of the one-call bundle flow to a stable HTTP error."""
    if isinstance(error, DuplicatePackageVersionError):
        return HTTPException(status_code=409, detail="Package version already exists.")
    if isinstance(error, IngestionLimitError):
        return HTTPException(status_code=413, detail=str(error))
    if isinstance(error, IngestionError):
        return HTTPException(status_code=422, detail=str(error))
    if isinstance(error, OSError):
        return HTTPException(status_code=503, detail="Artifact storage is unavailable.")
    if isinstance(error, SQLAlchemyError):
        return HTTPException(status_code=503, detail="Audit run could not be persisted.")
    return HTTPException(status_code=500, detail="The audit failed unexpectedly.")


BUNDLE_ERRORS = (DuplicatePackageVersionError, IngestionError, OSError, SQLAlchemyError)


async def receive_bundle(request: Request, limits: IngestionLimits):
    """Store the uploaded ZIP in a temporary file and list its paths; the caller closes the file."""
    incoming_root = default_storage_root() / ".incoming"
    incoming_root.mkdir(parents=True, exist_ok=True)
    archive = tempfile.TemporaryFile(mode="w+b", dir=incoming_root)
    try:
        await stream_archive(request, limits, archive)
        paths = archive_file_paths(archive, limits)
        if not paths:
            raise IngestionError("ZIP archive must contain at least one file.")
    except BaseException:
        archive.close()
        raise
    return archive, paths


def audit_archive(session: Session, archive, paths, package_id: str, version: str, limits, progress=None,
                  llm_consent: bool = False):
    """Register, ingest and audit one uploaded bundle; the caller commits or rolls back."""
    if progress:
        progress({"type": "plan", "files": len(paths), **quality_plan()})
    repository = PackageRepository(session)
    # Register first so a duplicate version is rejected before any blob is written.
    repository.add(AgentPackage(package_id=package_id, version=version, artifacts=[infer_artifact(path) for path in paths]))
    stored, fingerprint = ingest_zip(archive, paths, default_storage_root(), limits)
    if progress:
        total = sum(item.size_bytes for item in stored)
        progress({"type": "stage", "id": "ingest", "value": str(len(stored)), "unit": "archivos", "bullets": [
            f"{len(stored)} archivo(s) recibidos, {total:,} bytes".replace(",", "."),
            "Rutas seguras: sin rutas absolutas, enlaces ni archivos cifrados",
            "Cada archivo guardado por su huella SHA-256",
        ]})
    ingested = repository.record_ingestion(
        package_id,
        version,
        fingerprint,
        {item.path: (item.sha256, item.size_bytes, item.storage_key) for item in stored},
    )
    assert ingested is not None
    return add_audit_run(session, ingested, progress, llm_consent)


@app.post(
    "/bundles",
    status_code=201,
    dependencies=[Depends(require_catalog_api_key)],
)
async def audit_bundle(
    package_id: Annotated[str, Query(min_length=1, max_length=255)],
    version: Annotated[str, Query(min_length=1, max_length=255)],
    request: Request,
    session: Annotated[Session, Depends(get_database_session)],
) -> JSONResponse:
    """File-first flow: derive the inventory from the ZIP, ingest it, and run the preflight."""
    limits = require_zip_request(request)
    try:
        archive, paths = await receive_bundle(request, limits)
        with archive:
            record = audit_archive(session, archive, paths, package_id, version, limits)
            session.commit()
    except BUNDLE_ERRORS as error:
        session.rollback()
        raise bundle_http_error(error) from error
    return JSONResponse(content=audit_run_response_data(record), status_code=201)


@app.post("/bundles/stream", dependencies=[Depends(require_catalog_api_key)])
async def audit_bundle_live(
    package_id: Annotated[str, Query(min_length=1, max_length=255)],
    version: Annotated[str, Query(min_length=1, max_length=255)],
    request: Request,
    session: Annotated[Session, Depends(get_database_session)],
    llm_consent: Annotated[bool, Query(description="Allow sending the agent's files to the configured LLM.")] = False,
) -> StreamingResponse:
    """Same flow as POST /bundles, reported as NDJSON events while it runs.

    Upload and archive errors still answer with an HTTP status; later failures arrive as an
    ``error`` event. The last event is ``run`` (the persisted run) or ``error``.
    """
    limits = require_zip_request(request)
    try:
        archive, paths = await receive_bundle(request, limits)
    except BUNDLE_ERRORS as error:
        raise bundle_http_error(error) from error
    if PackageRepository(session).get(package_id, version) is not None:
        archive.close()
        raise bundle_http_error(DuplicatePackageVersionError(package_id))

    events: queue.Queue = queue.Queue()
    # The request session closes when this handler returns; the worker opens its own on the same engine.
    engine = session.get_bind()

    def work() -> None:
        try:
            with Session(engine) as worker_session:
                try:
                    record = audit_archive(
                        worker_session, archive, paths, package_id, version, limits, events.put, llm_consent
                    )
                    worker_session.commit()
                    events.put({"type": "run", "run": audit_run_response_data(record)})
                except Exception as error:
                    worker_session.rollback()
                    if not isinstance(error, BUNDLE_ERRORS):
                        logging.getLogger(__name__).exception("Live bundle audit failed")
                    failure = bundle_http_error(error)
                    events.put({"type": "error", "status": failure.status_code, "detail": failure.detail})
        finally:
            archive.close()
            events.put(None)

    threading.Thread(target=work, name="aqa-live-audit", daemon=True).start()

    def lines() -> Iterator[str]:
        # Starlette iterates sync generators in a worker thread, so the blocking get is fine.
        while (event := events.get()) is not None:
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


@app.get("/llm/status", dependencies=[Depends(require_catalog_api_key)])
def get_llm_status() -> JSONResponse:
    """Which LLM provider is configured and whether AQA can use it; never returns keys."""
    return JSONResponse(content=provider_status())


@app.get("/runs", dependencies=[Depends(require_catalog_api_key)])
def list_audit_runs(
    session: Annotated[Session, Depends(get_database_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> JSONResponse:
    return JSONResponse(
        content=[
            {
                "run_id": record.run_id,
                "package_id": record.package_id,
                "version": record.version,
                "overall_outcome": record.overall_outcome,
                "created_at": record.created_at.isoformat() if record.created_at else None,
                "agent_name": record.results_json.get("profile", {}).get("name"),
                "quality": {
                    key: (record.results_json.get("quality") or {}).get("overall", {}).get(key)
                    for key in ("score", "label", "level")
                } | {
                    "blockers": len((record.results_json.get("quality") or {}).get("blockers", [])),
                    "risk": ((record.results_json.get("quality") or {}).get("risk") or {}).get("level"),
                },
                "behaviour_status": (record.results_json.get("behaviour") or {}).get("status"),
                "outcome_counts": Counter(
                    check.get("outcome") for check in record.results_json.get("checks", [])
                ),
            }
            for record in AuditRunRepository(session).list_recent(limit)
        ]
    )


# The built product UI is optional; API routes above always take precedence.
WEB_DIST = Path(__file__).resolve().parents[1] / "web" / "dist"
if WEB_DIST.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
