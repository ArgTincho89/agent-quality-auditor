import os
import secrets
from collections.abc import Iterator
import tempfile
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from aqa_core.artifact_ingestion import (
    IngestionError,
    IngestionLimitError,
    IngestionLimits,
    canonical_archive_path,
    default_storage_root,
    ingest_zip,
)
from aqa_core.contracts import AgentPackage
from aqa_core.persistence import (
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

    try:
        storage_root = default_storage_root()
        incoming_root = storage_root / ".incoming"
        incoming_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(mode="w+b", dir=incoming_root) as archive:
            received = 0
            async for chunk in request.stream():
                received += len(chunk)
                if received > limits.max_compressed_bytes:
                    raise HTTPException(status_code=413, detail="Compressed archive exceeds the request size limit.")
                archive.write(chunk)
            archive.seek(0)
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
