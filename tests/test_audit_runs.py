import asyncio
import hashlib
import io
import json
import zipfile
from collections.abc import Iterator
from urllib.parse import quote

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from aqa_api.main import app, get_database_session
from aqa_core.persistence import AuditRunRecord, Base


API_TOKEN = "test-only-audit-run-token"


@pytest.fixture
def audit_database(tmp_path, monkeypatch: pytest.MonkeyPatch) -> Iterator[object]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    monkeypatch.setenv("AQA_API_TOKEN", API_TOKEN)
    monkeypatch.setenv("AQA_ARTIFACT_DIR", str(tmp_path / "artifact-store"))

    def override_database_session() -> Iterator[Session]:
        with Session(engine) as session:
            try:
                yield session
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_database_session] = override_database_session
    yield engine
    app.dependency_overrides.pop(get_database_session, None)
    engine.dispose()


def request(
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    json_body: dict[str, object] | None = None,
    content: bytes | None = None,
) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            return await client.request(
                method, path, headers=headers, json=json_body, content=content
            )

    return asyncio.run(send())


def auth_headers(content_type: str | None = None) -> dict[str, str]:
    headers = {"X-AQA-API-Key": API_TOKEN}
    if content_type is not None:
        headers["Content-Type"] = content_type
    return headers


def make_zip(files: dict[str, bytes]) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    return stream.getvalue()


def package_payload(
    package_id: str,
    artifacts: list[dict[str, object]],
    *,
    domain: str = "generic-test-domain",
) -> dict[str, object]:
    return {
        "package_id": package_id,
        "version": "1.0",
        "manifest": {"domain": domain, "capabilities": ["declared-capability"]},
        "artifacts": artifacts,
    }


def register_and_ingest(
    package_id: str,
    files: dict[str, bytes],
    kinds: dict[str, str],
    *,
    domain: str = "generic-test-domain",
) -> str:
    inventory = [
        {"path": path, "kind": kinds[path], "media_type": "text/markdown" if path.endswith(".md") else None}
        for path in files
    ]
    created = request(
        "POST",
        "/packages",
        headers=auth_headers(),
        json_body=package_payload(package_id, inventory, domain=domain),
    )
    assert created.status_code == 201, created.text
    encoded_id = quote(package_id, safe="")
    ingested = request(
        "POST",
        f"/packages/{encoded_id}/versions/1.0/artifacts",
        headers=auth_headers("application/zip"),
        content=make_zip(files),
    )
    assert ingested.status_code == 200, ingested.text
    return encoded_id


def start_run(encoded_id: str) -> httpx.Response:
    return request(
        "POST",
        f"/packages/{encoded_id}/versions/1.0/runs",
        headers=auth_headers(),
    )


def test_happy_path_persists_ordered_preflight_and_renders_html(
    audit_database, tmp_path
) -> None:
    package_id = "multi-artifact-agent"
    files = {
        "docs/guide.md": b"# Guide\nThis text is inert.",
        "skills/review.md": b"# Review skill\nNo behavior is inferred.",
        "tools/schema.json": b'{"type":"object","properties":{}}',
        "data/opaque.bin": b"opaque bytes",
    }
    kinds = {
        "docs/guide.md": "documentation",
        "skills/review.md": "skill",
        "tools/schema.json": "tool_schema",
        "data/opaque.bin": "unclassified_extension",
    }
    encoded_id = register_and_ingest(package_id, files, kinds)

    created = start_run(encoded_id)

    assert created.status_code == 201
    run = created.json()
    assert run["package_id"] == package_id
    assert run["version"] == "1.0"
    assert run["created_at"]
    assert run["overall_state"] == "completed"
    assert run["overall_outcome"] == "inconclusive"
    assert run["profile"] == {
        "domain": "generic-test-domain",
        "capabilities": ["declared-capability"],
        "source": "explicit manifest/package metadata only",
    }
    assert [stage["stage_id"] for stage in run["pipeline"]] == [
        "profile",
        "plan",
        "deterministic_checks",
        "report",
    ]
    assert [check["check_id"] for check in run["checks"]] == [
        "artifact_integrity",
        "markdown_non_empty",
        "artifact_integrity",
        "markdown_non_empty",
        "artifact_integrity",
        "tool_schema_json_object",
        "artifact_integrity",
        "content_format_not_assessed",
    ]
    assert [check["outcome"] for check in run["checks"]] == [
        "passed",
        "passed",
        "passed",
        "passed",
        "passed",
        "passed",
        "passed",
        "not_assessed",
    ]
    assert all(
        candidate["applicability"] in {"applicable", "inapplicable"}
        and candidate["reason"]
        for artifact_plan in run["plan"]
        for candidate in artifact_plan["checks"]
    )
    assert "No behavior is inferred" not in json.dumps(run["profile"])
    assert all(
        check["evidence_refs"][0]["artifact_path"] == check["artifact_path"]
        and check["evidence_refs"][0]["sha256"] == check["artifact_sha256"]
        for check in run["checks"]
    )

    retrieved = request("GET", f"/runs/{run['run_id']}", headers=auth_headers())
    assert retrieved.status_code == 200
    assert retrieved.json() == run
    report = request("GET", f"/runs/{run['run_id']}/report", headers=auth_headers())
    assert report.status_code == 200
    assert report.headers["content-type"].startswith("text/html")
    assert "Ordered pipeline" in report.text
    assert "Check results" in report.text
    assert "Applicability and reason" in report.text
    assert "not_assessed" in report.text
    assert "Static package preflight only" in report.text
    assert not list(tmp_path.glob("**/*.py"))


@pytest.mark.parametrize("blob_state", ["missing", "mismatched"])
def test_integrity_failure_is_safe_and_prevents_content_passes(
    audit_database, tmp_path, blob_state: str
) -> None:
    package_id = f"integrity-{blob_state}"
    path = "docs/guide.md"
    encoded_id = register_and_ingest(
        package_id,
        {path: b"# Original"},
        {path: "documentation"},
    )
    digest = hashlib.sha256(b"# Original").hexdigest()
    blob = tmp_path / "artifact-store" / "sha256" / digest[:2] / digest
    if blob_state == "missing":
        blob.unlink()
    else:
        blob.write_bytes(b"changed bytes")

    run = start_run(encoded_id).json()

    integrity, markdown = run["checks"]
    assert integrity["check_id"] == "artifact_integrity"
    assert integrity["outcome"] == "failed"
    assert markdown["check_id"] == "markdown_non_empty"
    assert markdown["outcome"] == "not_assessed"
    assert markdown["execution_status"] == "not_run"
    assert run["overall_outcome"] == "failed"
    assert "C:\\" not in json.dumps(run)


def test_empty_markdown_fails_non_empty_check(audit_database) -> None:
    encoded_id = register_and_ingest(
        "empty-markdown",
        {"docs/empty.md": b""},
        {"docs/empty.md": "documentation"},
    )

    run = start_run(encoded_id).json()

    assert [check["outcome"] for check in run["checks"]] == ["passed", "failed"]
    assert run["checks"][1]["error"] == "Expected at least one stored byte."


def test_malformed_tool_schema_json_fails_without_executing_contents(audit_database) -> None:
    encoded_id = register_and_ingest(
        "malformed-schema",
        {"tools/schema.json": b"{malformed"},
        {"tools/schema.json": "tool_schema"},
    )

    run = start_run(encoded_id).json()

    schema_result = run["checks"][1]
    assert schema_result["check_id"] == "tool_schema_json_object"
    assert schema_result["outcome"] == "failed"
    assert schema_result["error"] == "JSON parsing failed."


def test_tool_schema_requires_a_top_level_json_object(audit_database) -> None:
    encoded_id = register_and_ingest(
        "array-schema",
        {"tools/schema.json": b"[]"},
        {"tools/schema.json": "tool_schema"},
    )

    run = start_run(encoded_id).json()

    schema_result = run["checks"][1]
    assert schema_result["outcome"] == "failed"
    assert schema_result["summary"] == "Tool schema JSON must have a top-level object."


def test_unknown_kinds_and_extensions_are_not_assessed(audit_database) -> None:
    encoded_id = register_and_ingest(
        "unknown-artifact",
        {
            "data/payload.custom": b"opaque content",
            "tools/future.json": b"not JSON and not declared as a tool schema",
        },
        {
            "data/payload.custom": "future_kind",
            "tools/future.json": "future_kind",
        },
    )

    run = start_run(encoded_id).json()

    assert [check["outcome"] for check in run["checks"]] == [
        "passed",
        "not_assessed",
        "passed",
        "not_assessed",
    ]
    assert all(check["applicability"] == "inapplicable" for check in run["checks"][1::2])
    assert run["overall_outcome"] == "inconclusive"


def test_missing_package_version_and_run_return_stable_404(audit_database) -> None:
    missing_package = start_run("missing-package")
    missing_version = request(
        "POST",
        "/packages/missing-package/versions/2.0/runs",
        headers=auth_headers(),
    )
    missing_run = request("GET", "/runs/missing-run", headers=auth_headers())
    missing_report = request(
        "GET", "/runs/missing-run/report", headers=auth_headers()
    )

    assert missing_package.status_code == 404
    assert missing_package.json() == {"detail": "Package version not found."}
    assert missing_version.status_code == 404
    assert missing_version.json() == {"detail": "Package version not found."}
    assert missing_run.status_code == 404
    assert missing_run.json() == {"detail": "Audit run not found."}
    assert missing_report.status_code == 404
    assert missing_report.json() == {"detail": "Audit run not found."}


def test_run_routes_require_the_shared_key(
    audit_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    encoded_id = register_and_ingest(
        "auth-protected-run",
        {"docs/guide.md": b"Guide"},
        {"docs/guide.md": "documentation"},
    )
    run = start_run(encoded_id).json()
    paths = [
        f"/packages/{encoded_id}/versions/1.0/runs",
        f"/runs/{run['run_id']}",
        f"/runs/{run['run_id']}/report",
    ]

    for path in paths:
        method = "POST" if path.endswith("/runs") else "GET"
        assert request(method, path).status_code == 401
        assert request(method, path, headers={"X-AQA-API-Key": "wrong"}).status_code == 401

    monkeypatch.delenv("AQA_API_TOKEN")
    assert request("GET", paths[1], headers=auth_headers()).status_code == 503


def test_html_report_escapes_package_metadata_paths_summaries_and_errors(
    audit_database, tmp_path
) -> None:
    package_id = "<svg onload=alert(1)>"
    artifact_path = "docs/<img src=x onerror=alert(1)>.md"
    encoded_id = register_and_ingest(
        package_id,
        {artifact_path: b"safe bytes"},
        {artifact_path: "documentation"},
        domain="<script>alert(1)</script>",
    )
    run = start_run(encoded_id).json()
    with Session(audit_database) as session:
        record = session.get(AuditRunRecord, run["run_id"])
        assert record is not None
        results = dict(record.results_json)
        results["pipeline"] = [
            {"stage_id": "profile", "state": "completed", "summary": "<script>stage()</script>"}
        ]
        results["checks"][0]["summary"] = "<script>summary()</script>"
        results["checks"][0]["error"] = "<img src=x onerror=error()>"
        record.results_json = results
        session.commit()

    response = request("GET", f"/runs/{run['run_id']}/report", headers=auth_headers())
    body = response.text

    assert response.status_code == 200
    assert "<script>" not in body
    assert "<svg/onload=" not in body
    assert "<img src=x onerror=" not in body
    assert "&lt;script&gt;stage()&lt;/script&gt;" in body
    assert "&lt;script&gt;summary()&lt;/script&gt;" in body
    assert "&lt;img src=x onerror=error()&gt;" in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
    assert "&lt;img src=x onerror=alert(1)&gt;.md" in body


def test_uningested_package_cannot_start_preflight(audit_database) -> None:
    created = request(
        "POST",
        "/packages",
        headers=auth_headers(),
        json_body=package_payload(
            "not-ingested",
            [{"path": "docs/guide.md", "kind": "documentation"}],
        ),
    )
    assert created.status_code == 201

    response = start_run("not-ingested")

    assert response.status_code == 409
    assert response.json() == {"detail": "Package version has not been ingested."}
