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
SYNTHETIC_AWS_ACCESS_KEY_ID = "AKIA" + "ABCDEFGHIJKLMNOP"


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
    catalog_manifest: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "package_id": package_id,
        "version": "1.0",
        "manifest": catalog_manifest or {
            "domain": domain,
            "capabilities": ["declared-capability"],
        },
        "artifacts": artifacts,
    }


def register_and_ingest(
    package_id: str,
    files: dict[str, bytes],
    kinds: dict[str, str],
    *,
    domain: str = "generic-test-domain",
    catalog_manifest: dict[str, object] | None = None,
    media_types: dict[str, str] | None = None,
) -> str:
    inventory = [
        {
            "path": path,
            "kind": kinds[path],
            "media_type": (media_types or {}).get(
                path, "text/markdown" if path.endswith(".md") else None
            ),
        }
        for path in files
    ]
    created = request(
        "POST",
        "/packages",
        headers=auth_headers(),
        json_body=package_payload(
            package_id, inventory, domain=domain, catalog_manifest=catalog_manifest
        ),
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
        "name": None,
        "version": None,
        "team": None,
        "purpose": None,
        "framework": None,
        "autonomy": None,
        "domain": "generic-test-domain",
        "capabilities": ["declared-capability"],
        "tools_count": None,
        "declared_fields": ["domain", "capabilities"],
        "source": "catalog_metadata",
        "status": "assessed",
        "artifact_path": None,
        "metadata_conflicts": [],
    }
    assert [stage["stage_id"] for stage in run["pipeline"]] == [
        "profile",
        "plan",
        "deterministic_checks",
        "quality_scoring",
        "behaviour",
        "report",
    ]
    assert [check["check_id"] for check in run["checks"]] == [
        "artifact_integrity",
        "markdown_non_empty",
        "credential_pattern_scan",
        "artifact_integrity",
        "markdown_non_empty",
        "credential_pattern_scan",
        "artifact_integrity",
        "tool_schema_json_object",
        "credential_pattern_scan",
        "artifact_integrity",
        "content_format_not_assessed",
        "credential_pattern_scan",
    ]
    assert [check["outcome"] for check in run["checks"]] == [
        "passed",
        "passed",
        "passed",
        "passed",
        "passed",
        "passed",
        "passed",
        "passed",
        "passed",
        "passed",
        "not_assessed",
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
    assert "Recorrido de la auditoría" in report.text
    assert "Higiene del paquete" in report.text
    assert "Aplicabilidad:" in report.text
    assert "Sin evaluar" in report.text and "not_assessed" in report.text
    assert "Calidad por aspecto" in report.text
    assert "Fuente del perfil" in report.text
    assert "<script" not in report.text
    assert not list(tmp_path.glob("**/*.py"))


def test_uploaded_agent_manifest_drives_profile_without_persisting_content(audit_database) -> None:
    manifest = b"""metadata:
  name: synthetic-agent
  version: 2.1
  team: quality
spec:
  purpose: Review synthetic examples
  framework: local
  autonomy: supervised
  domain: software_development
  capabilities: [review, summarize]
  tools_count: 2
private_note: DO_NOT_PERSIST_THIS_MANIFEST_CONTENT
"""
    encoded_id = register_and_ingest(
        "uploaded-manifest-profile",
        {"agent.yaml": manifest, "docs/guide.md": b"Synthetic guide."},
        {"agent.yaml": "configuration", "docs/guide.md": "documentation"},
        catalog_manifest={"domain": "software_development"},
    )

    response = start_run(encoded_id)
    run = response.json()
    profile = run["profile"]

    assert response.status_code == 201
    assert profile["source"] == "uploaded_manifest"
    assert profile["artifact_path"] == "agent.yaml"
    assert profile["status"] == "assessed"
    assert profile["name"] == "synthetic-agent"
    assert profile["version"] == "2.1"
    assert profile["team"] == "quality"
    assert profile["purpose"] == "Review synthetic examples"
    assert profile["framework"] == "local"
    assert profile["autonomy"] == "supervised"
    assert profile["domain"] == "software_development"
    assert profile["capabilities"] == ["review", "summarize"]
    assert profile["tools_count"] == 2
    assert profile["declared_fields"] == [
        "name", "version", "team", "purpose", "framework", "autonomy",
        "domain", "capabilities", "tools_count",
    ]
    assert profile["metadata_conflicts"] == []
    assert "DO_NOT_PERSIST_THIS_MANIFEST_CONTENT" not in json.dumps(run)
    assert "endpoint" not in json.dumps(run).lower()
    with Session(audit_database) as session:
        persisted = session.get(AuditRunRecord, run["run_id"])
        assert persisted is not None
        assert "DO_NOT_PERSIST_THIS_MANIFEST_CONTENT" not in json.dumps(
            persisted.results_json
        )
    manifest_scan = next(
        check
        for check in run["checks"]
        if check["artifact_path"] == "agent.yaml"
        and check["check_id"] == "credential_pattern_scan"
    )
    assert manifest_scan["outcome"] == "passed"
    report = request("GET", f"/runs/{run['run_id']}/report", headers=auth_headers())
    assert "uploaded_manifest" in report.text
    assert "agent.yaml" in report.text
    assert "Campos declarados" in report.text


@pytest.mark.parametrize(
    ("family", "manifest_reference", "reference_path"),
    [
        ("prompts.system", "prompts: {system: docs/system.custom}", "docs/system.custom"),
        ("knowledge[*].path", "knowledge: [{path: docs/knowledge.custom}]", "docs/knowledge.custom"),
        ("tools[*].spec", "tools: [{spec: tools/search.custom}]", "tools/search.custom"),
    ],
)
@pytest.mark.parametrize("present", [True, False], ids=["present", "missing"])
def test_manifest_reference_families_check_only_uploaded_inventory(
    audit_database, family: str, manifest_reference: str, reference_path: str, present: bool
) -> None:
    manifest = f"spec:\n  {manifest_reference}\n".encode()
    files = {"agent.yaml": manifest}
    kinds = {"agent.yaml": "agent_manifest"}
    if present:
        files[reference_path] = b"OPAQUE_REFERENCED_CONTENT_SENTINEL"
        kinds[reference_path] = "future_payload"
    encoded_id = register_and_ingest(
        f"manifest-reference-{family.split('.')[0]}-{present}", files, kinds
    )

    run = start_run(encoded_id).json()
    result = next(
        check
        for check in run["checks"]
        if check["check_id"] == "manifest_reference_inventory"
        and check["reference_family"] == family
    )

    assert result["outcome"] == ("passed" if present else "failed")
    assert result["reference_path"] == reference_path
    manifest_hash = next(
        check["artifact_sha256"] for check in run["checks"]
        if check["artifact_path"] == "agent.yaml" and check["check_id"] == "artifact_integrity"
    )
    expected_evidence = [{"artifact_path": "agent.yaml", "sha256": manifest_hash}]
    if present:
        target_hash = next(
            check["artifact_sha256"] for check in run["checks"]
            if check["artifact_path"] == reference_path and check["check_id"] == "artifact_integrity"
        )
        expected_evidence.append({"artifact_path": reference_path, "sha256": target_hash})
        assert "referenced content and behavior were not validated" in result["summary"]
    else:
        assert "missing from the uploaded artifact inventory" in result["summary"]
    assert result["evidence_refs"] == expected_evidence
    if present:
        independent = next(
            check for check in run["checks"]
            if check["artifact_path"] == reference_path
            and check["check_id"] == "content_format_not_assessed"
        )
        assert independent["outcome"] == "not_assessed"
    assert "OPAQUE_REFERENCED_CONTENT_SENTINEL" not in json.dumps(run)


def test_manifest_duplicate_references_are_checked_without_expanding_content(audit_database) -> None:
    content = b"spec:\n  knowledge:\n    - path: docs/shared.custom\n    - path: docs/shared.custom\n"
    encoded_id = register_and_ingest(
        "duplicate-manifest-references",
        {"agent.yaml": content, "docs/shared.custom": b"PRIVATE_FILE_CONTENT_SENTINEL"},
        {"agent.yaml": "agent_manifest", "docs/shared.custom": "future_payload"},
    )

    run = start_run(encoded_id).json()
    results = [
        check for check in run["checks"]
        if check["check_id"] == "manifest_reference_inventory"
        and check["reference_family"] == "knowledge[*].path"
    ]

    assert len(results) == 2
    assert all(check["outcome"] == "passed" for check in results)
    assert all(check["reference_path"] == "docs/shared.custom" for check in results)
    assert "PRIVATE_FILE_CONTENT_SENTINEL" not in json.dumps(run)
    with Session(audit_database) as session:
        persisted = session.get(AuditRunRecord, run["run_id"])
        assert persisted is not None
        assert "PRIVATE_FILE_CONTENT_SENTINEL" not in json.dumps(persisted.results_json)


def test_inline_tools_and_omitted_reference_fields_are_inapplicable(audit_database) -> None:
    encoded_id = register_and_ingest(
        "inline-and-omitted-manifest-references",
        {"agent.yaml": b"spec:\n  tools:\n    - name: inline-tool\n      description: inline only\n"},
        {"agent.yaml": "agent_manifest"},
    )

    run = start_run(encoded_id).json()
    results = {
        check["reference_family"]: check
        for check in run["checks"]
        if check["check_id"] == "manifest_reference_inventory"
    }

    assert set(results) == {"prompts.system", "knowledge[*].path", "tools[*].spec"}
    assert all(check["outcome"] == "not_assessed" for check in results.values())
    assert all(check["applicability"] == "inapplicable" for check in results.values())
    assert all(check["execution_status"] == "not_run" for check in results.values())


@pytest.mark.parametrize(
    ("reference_structure", "family"),
    [
        ("prompts: {system: [unsupported]}", "prompts.system"),
        ("knowledge: [{path: 7}]", "knowledge[*].path"),
        ("tools: [{spec: {inline: true}}]", "tools[*].spec"),
    ],
)
def test_malformed_manifest_reference_claims_are_not_assessed(
    audit_database, reference_structure: str, family: str
) -> None:
    encoded_id = register_and_ingest(
        "malformed-manifest-reference",
        {"agent.yaml": f"spec:\n  {reference_structure}\n".encode()},
        {"agent.yaml": "agent_manifest"},
    )

    run = start_run(encoded_id).json()
    result = next(
        check for check in run["checks"]
        if check["check_id"] == "manifest_reference_inventory"
        and check["reference_family"] == family
    )

    assert result["outcome"] == "not_assessed"
    assert result["applicability"] == "applicable"
    assert result["execution_status"] == "not_run"
    assert result["reference_path"] is None


def test_manifest_reference_results_are_bounded(audit_database) -> None:
    entries = "\n".join(f"    - path: docs/reference-{index}.custom" for index in range(1_001))
    manifest = f"spec:\n  knowledge:\n{entries}\n".encode()
    encoded_id = register_and_ingest(
        "bounded-manifest-reference-results",
        {"agent.yaml": manifest},
        {"agent.yaml": "agent_manifest"},
    )

    run = start_run(encoded_id).json()
    results = [
        check for check in run["checks"]
        if check["check_id"] == "manifest_reference_inventory"
    ]

    assert len(results) == 1_000
    assert results[-1]["outcome"] == "not_assessed"
    assert "count exceeds" in results[-1]["summary"]


@pytest.mark.parametrize(
    ("manifest_path", "expected_reason"),
    [
        ("../private/UNSAFE_REFERENCE_SENTINEL", "not a safe canonical relative path"),
        ("C:/private/UNSAFE_REFERENCE_SENTINEL", "not a safe canonical relative path"),
        ("folder\\private\\UNSAFE_REFERENCE_SENTINEL", "not a safe canonical relative path"),
    ],
)
def test_unsafe_manifest_reference_is_failed_without_echoing_input(
    audit_database, manifest_path: str, expected_reason: str
) -> None:
    manifest = f"spec:\n  prompts:\n    system: {json.dumps(manifest_path)}\n".encode()
    encoded_id = register_and_ingest(
        "unsafe-manifest-reference", {"agent.yaml": manifest}, {"agent.yaml": "agent_manifest"}
    )

    run = start_run(encoded_id).json()
    result = next(
        check for check in run["checks"]
        if check["check_id"] == "manifest_reference_inventory"
        and check["reference_family"] == "prompts.system"
    )

    assert result["outcome"] == "failed"
    assert result["reference_path"] is None
    assert expected_reason in result["summary"]
    assert manifest_path not in json.dumps(run)
    assert "UNSAFE_REFERENCE_SENTINEL" not in json.dumps(run)


def test_manifest_reference_path_is_html_escaped_and_private_data_is_not_persisted(
    audit_database, capsys: pytest.CaptureFixture[str]
) -> None:
    reference_path = "docs/<script>alert(1)</script>.custom"
    manifest = f"spec:\n  prompts:\n    system: {json.dumps(reference_path)}\n  private_note: PRIVATE_MANIFEST_SENTINEL\n".encode()
    encoded_id = register_and_ingest(
        "escaped-manifest-reference",
        {"agent.yaml": manifest},
        {"agent.yaml": "agent_manifest"},
    )

    run = start_run(encoded_id).json()
    report = request("GET", f"/runs/{run['run_id']}/report", headers=auth_headers()).text
    captured = capsys.readouterr()
    serialized = json.dumps(run)
    with Session(audit_database) as session:
        persisted = session.get(AuditRunRecord, run["run_id"])
        assert persisted is not None
        serialized_persisted = json.dumps(persisted.results_json)

    assert "<script>alert(1)</script>.custom" not in report
    assert "&lt;script&gt;alert(1)&lt;/script&gt;.custom" in report
    assert reference_path in serialized
    assert all(
        "PRIVATE_MANIFEST_SENTINEL" not in output
        for output in (serialized, serialized_persisted, report, captured.out, captured.err)
    )


def test_multiple_manifests_do_not_run_reference_checks(audit_database) -> None:
    encoded_id = register_and_ingest(
        "ambiguous-manifest-references",
        {
            "one.agent.yaml": b"spec: {prompts: {system: docs/one.custom}}\n",
            "alternate.yaml": b"spec: {prompts: {system: docs/two.custom}}\n",
        },
        {"one.agent.yaml": "agent_manifest", "alternate.yaml": "agent_manifest"},
    )

    run = start_run(encoded_id).json()

    assert run["profile"]["status"] == "ambiguous"
    assert not any(check["check_id"] == "manifest_reference_inventory" for check in run["checks"])


def test_manifest_reference_integrity_failure_prevents_reference_parsing(
    audit_database, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = b"spec: {prompts: {system: docs/hidden.custom}}\n"
    encoded_id = register_and_ingest(
        "manifest-reference-integrity-failure",
        {"agent.yaml": content},
        {"agent.yaml": "agent_manifest"},
    )
    digest = hashlib.sha256(content).hexdigest()
    (tmp_path / "artifact-store" / "sha256" / digest[:2] / digest).write_bytes(b"corrupt")

    def unexpected_parse(*args, **kwargs):
        raise AssertionError("Manifest with failed integrity must not be parsed.")

    monkeypatch.setattr("aqa_core.audit.yaml.safe_load", unexpected_parse)
    run = start_run(encoded_id).json()

    assert run["profile"]["status"] == "not_assessed"
    assert not any(check["check_id"] == "manifest_reference_inventory" for check in run["checks"])


def test_profile_uses_uploaded_values_and_emits_catalog_conflict(audit_database) -> None:
    encoded_id = register_and_ingest(
        "conflicting-profile",
        {"profiles/primary.agent.yaml": b"spec:\n  domain: uploaded-domain\n"},
        {"profiles/primary.agent.yaml": "unclassified"},
        catalog_manifest={"domain": "catalog-domain"},
    )

    run = start_run(encoded_id).json()

    assert run["profile"]["domain"] == "uploaded-domain"
    assert run["profile"]["metadata_conflicts"] == ["domain"]
    conflict = next(
        check for check in run["checks"]
        if check["check_id"] == "manifest_metadata_conflict"
    )
    assert conflict["outcome"] == "failed"
    assert "domain" in conflict["summary"]


def test_profile_falls_back_to_explicit_catalog_metadata_without_manifest(audit_database) -> None:
    encoded_id = register_and_ingest(
        "catalog-profile-fallback",
        {"notes/readme.txt": b"No profiling information in this text."},
        {"notes/readme.txt": "opaque"},
        catalog_manifest={"domain": "declared-catalog-domain"},
    )

    profile = start_run(encoded_id).json()["profile"]

    assert profile["source"] == "catalog_metadata"
    assert profile["domain"] == "declared-catalog-domain"
    assert profile["artifact_path"] is None
    assert profile["declared_fields"] == ["domain"]


def test_yaml_configuration_syntax_does_not_infer_agent_profile(audit_database) -> None:
    encoded_id = register_and_ingest(
        "yaml-config-not-profiled",
        {
            "config/settings.yaml": (
                b"metadata: {name: not-an-agent-manifest}\n"
                b"spec: {domain: inferred-domain}\n"
            )
        },
        {"config/settings.yaml": "configuration"},
    )

    run = start_run(encoded_id).json()
    profile = run["profile"]

    assert profile["source"] == "catalog_metadata"
    assert profile["name"] is None
    assert profile["domain"] == "generic-test-domain"
    assert sum(check["check_id"] == "yaml_syntax" for check in run["checks"]) == 1


def test_multiple_recognized_manifests_are_ambiguous_and_not_parsed(
    audit_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    encoded_id = register_and_ingest(
        "ambiguous-manifests",
        {
            "one.agent.yaml": b"metadata: {name: first}\n",
            "alternate.yaml": b"metadata: {name: second}\n",
        },
        {"one.agent.yaml": "configuration", "alternate.yaml": "agent_manifest"},
    )

    def unexpected_parse(*args, **kwargs):
        raise AssertionError("Ambiguous manifest content must not be parsed.")

    monkeypatch.setattr("aqa_core.audit.yaml.safe_load", unexpected_parse)
    run = start_run(encoded_id).json()

    assert run["profile"]["status"] == "ambiguous"
    assert run["profile"]["source"] == "ambiguous_uploaded_manifests"
    assert run["profile"]["artifact_paths"] == ["one.agent.yaml", "alternate.yaml"]
    assert run["profile"]["declared_fields"] == []
    result = next(check for check in run["checks"] if check["check_id"] == "agent_manifest_profile")
    assert result["outcome"] == "not_assessed"
    assert result["execution_status"] == "not_run"


@pytest.mark.parametrize(
    ("content", "expected_error"),
    [
        (b"metadata: [unterminated\n", "Manifest YAML could not be parsed safely."),
        (
            b"metadata: {name: first}\n---\nmetadata: {name: second}\n",
            "Manifest YAML could not be parsed safely.",
        ),
        (
            b"!!python/object/apply:os.system ['echo unsafe']\n",
            "Manifest YAML could not be parsed safely.",
        ),
        (b"- not\n- a\n- mapping\n", "Manifest root must be a mapping."),
    ],
)
def test_unsafe_or_invalid_manifest_documents_fail_with_sanitized_reason(
    audit_database, content: bytes, expected_error: str
) -> None:
    encoded_id = register_and_ingest(
        "invalid-manifest",
        {"agent.yml": content},
        {"agent.yml": "configuration"},
    )

    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "agent_manifest_profile")

    assert run["profile"]["status"] == "failed"
    assert result["outcome"] == "failed"
    assert result["error"] == expected_error
    assert content.decode("utf-8", errors="ignore") not in json.dumps(run)


@pytest.mark.parametrize("manifest_kind", ["deep", "aliases"])
def test_excessive_manifest_nesting_or_aliases_is_rejected(
    audit_database, manifest_kind: str
) -> None:
    if manifest_kind == "deep":
        content = ("root: " + "[" * 30 + "value" + "]" * 30 + "\n").encode()
    else:
        aliases = ", ".join("*base" for _ in range(10_050))
        content = f"base: &base [value]\nitems: [{aliases}]\n".encode()
    encoded_id = register_and_ingest(
        f"bounded-manifest-{manifest_kind}",
        {"agent.yaml": content},
        {"agent.yaml": "agent_manifest"},
    )

    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "agent_manifest_profile")

    assert result["outcome"] == "failed"
    assert result["error"] == "Manifest structure exceeds supported safety limits."


def test_over_size_manifest_is_rejected_before_yaml_parse(
    audit_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aqa_core.audit import MAX_MANIFEST_BYTES

    incompressible_content = b"".join(
        hashlib.sha256(index.to_bytes(4, "big")).digest()
        for index in range((MAX_MANIFEST_BYTES + 32) // 32)
    )
    encoded_id = register_and_ingest(
        "oversize-manifest",
        {"agent.yaml": incompressible_content},
        {"agent.yaml": "agent_manifest"},
    )

    def unexpected_parse(*args, **kwargs):
        raise AssertionError("Oversize manifest must not be parsed.")

    monkeypatch.setattr("aqa_core.audit.yaml.safe_load", unexpected_parse)
    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "agent_manifest_profile")

    assert result["outcome"] == "failed"
    assert result["error"] == "Manifest exceeds the 1 MiB size limit."


@pytest.mark.parametrize("blob_state", ["missing", "corrupt"])
def test_manifest_integrity_failure_prevents_yaml_parse(
    audit_database, tmp_path, monkeypatch: pytest.MonkeyPatch, blob_state: str
) -> None:
    encoded_id = register_and_ingest(
        f"manifest-integrity-{blob_state}",
        {"agent.yaml": b"metadata: {name: synthetic}\n"},
        {"agent.yaml": "agent_manifest"},
    )
    digest = hashlib.sha256(b"metadata: {name: synthetic}\n").hexdigest()
    blob = tmp_path / "artifact-store" / "sha256" / digest[:2] / digest
    if blob_state == "missing":
        blob.unlink()
    else:
        blob.write_bytes(b"corrupt manifest bytes")

    def unexpected_parse(*args, **kwargs):
        raise AssertionError("Manifest with failed integrity must not be parsed.")

    monkeypatch.setattr("aqa_core.audit.yaml.safe_load", unexpected_parse)
    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "agent_manifest_profile")

    assert run["profile"]["status"] == "not_assessed"
    assert result["outcome"] == "not_assessed"
    assert result["execution_status"] == "not_run"


def test_missing_manifest_fields_remain_unknown(audit_database) -> None:
    encoded_id = register_and_ingest(
        "partial-manifest",
        {"manifest.agent.yaml": b"metadata: {name: partial-agent}\n"},
        {"manifest.agent.yaml": "unclassified"},
    )

    profile = start_run(encoded_id).json()["profile"]

    assert profile["name"] == "partial-agent"
    assert profile["domain"] is None
    assert profile["capabilities"] is None
    assert profile["tools_count"] is None
    assert profile["declared_fields"] == ["name"]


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

    integrity = next(
        check for check in run["checks"] if check["check_id"] == "artifact_integrity"
    )
    markdown = next(
        check for check in run["checks"] if check["check_id"] == "markdown_non_empty"
    )
    credential_scan = next(
        check
        for check in run["checks"]
        if check["check_id"] == "credential_pattern_scan"
    )
    assert integrity["check_id"] == "artifact_integrity"
    assert integrity["outcome"] == "failed"
    assert markdown["check_id"] == "markdown_non_empty"
    assert markdown["outcome"] == "not_assessed"
    assert markdown["execution_status"] == "not_run"
    assert credential_scan["outcome"] == "not_assessed"
    assert credential_scan["execution_status"] == "not_run"
    assert run["overall_outcome"] == "failed"
    assert "C:\\" not in json.dumps(run)


def test_empty_markdown_fails_non_empty_check(audit_database) -> None:
    encoded_id = register_and_ingest(
        "empty-markdown",
        {"docs/empty.md": b""},
        {"docs/empty.md": "documentation"},
    )

    run = start_run(encoded_id).json()

    assert [check["outcome"] for check in run["checks"]] == ["passed", "failed", "passed"]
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
    assert [
        candidate["check_id"] for candidate in run["plan"][0]["checks"]
    ].count("json_syntax") == 0
    assert [check["check_id"] for check in run["checks"]].count("json_syntax") == 0


def test_recognized_json_syntax_accepts_any_top_level_type(audit_database) -> None:
    encoded_id = register_and_ingest(
        "json-syntax-valid-types",
        {
            "data/object.json": b'{"value":"JSON_CONTENT_SENTINEL"}',
            "data/scalar.json": b'"synthetic scalar"',
            "data/array.json": b'[1, true, null]',
        },
        {
            "data/object.json": "configuration",
            "data/scalar.json": "configuration",
            "data/array.json": "configuration",
        },
    )

    run = start_run(encoded_id).json()
    results = {
        check["artifact_path"]: check
        for check in run["checks"]
        if check["check_id"] == "json_syntax"
    }

    assert set(results) == {
        "data/object.json",
        "data/scalar.json",
        "data/array.json",
    }
    assert all(result["outcome"] == "passed" for result in results.values())
    assert all(
        result["evidence_refs"] == [
            {"artifact_path": result["artifact_path"], "sha256": result["artifact_sha256"]}
        ]
        for result in results.values()
    )


def test_json_syntax_recognizes_explicit_application_json_media_type(
    audit_database,
) -> None:
    encoded_id = register_and_ingest(
        "json-syntax-media-type",
        {"payload/data.blob": b"42"},
        {"payload/data.blob": "unclassified"},
        media_types={"payload/data.blob": "application/json; charset=utf-8"},
    )

    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "json_syntax")

    assert result["artifact_path"] == "payload/data.blob"
    assert result["outcome"] == "passed"


def test_malformed_json_fails_with_sanitized_error(audit_database) -> None:
    content = b'{"payload":"JSON_SYNTAX_SNIPPET_SENTINEL",}'
    encoded_id = register_and_ingest(
        "json-syntax-malformed",
        {"config/settings.json": content},
        {"config/settings.json": "configuration"},
    )

    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "json_syntax")

    assert result["outcome"] == "failed"
    assert result["summary"] == "Recognized JSON artifact has invalid JSON syntax."
    assert result["error"] == "JSON syntax validation failed."
    assert "JSON_SYNTAX_SNIPPET_SENTINEL" not in json.dumps(run)


def test_invalid_utf8_json_is_not_assessed(audit_database) -> None:
    encoded_id = register_and_ingest(
        "json-syntax-invalid-utf8",
        {"config/settings.json": b"\xff\xfe"},
        {"config/settings.json": "configuration"},
    )

    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "json_syntax")

    assert result["outcome"] == "not_assessed"
    assert result["execution_status"] == "not_run"
    assert result["summary"] == (
        "Recognized JSON artifact is not valid UTF-8; syntax was not assessed."
    )


def test_oversized_json_is_not_assessed_before_parsing(
    audit_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aqa_core.audit import MAX_JSON_SYNTAX_BYTES

    encoded_id = register_and_ingest(
        "json-syntax-oversized",
        {
            "config/settings.json": b"".join(
                hashlib.sha256(index.to_bytes(4, "big")).digest()
                for index in range((MAX_JSON_SYNTAX_BYTES + 32) // 32)
            )
        },
        {"config/settings.json": "configuration"},
    )

    def unexpected_parse(*args, **kwargs):
        raise AssertionError("Oversized JSON must not be parsed.")

    monkeypatch.setattr("aqa_core.audit._read_verified_blob", unexpected_parse)
    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "json_syntax")

    assert result["outcome"] == "not_assessed"
    assert result["execution_status"] == "not_run"
    assert "1 MiB" in result["summary"]


@pytest.mark.parametrize("constant", [b"NaN", b"Infinity", b"-Infinity"])
def test_non_standard_json_constants_fail_with_generic_error(
    audit_database, constant: bytes
) -> None:
    encoded_id = register_and_ingest(
        "json-syntax-nonstandard-constant",
        {"config/settings.json": b'{"value":' + constant + b"}"},
        {"config/settings.json": "configuration"},
    )

    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "json_syntax")

    assert result["outcome"] == "failed"
    assert result["error"] == "JSON syntax validation failed."
    assert constant.decode() not in json.dumps(run)


def test_unknown_extension_is_not_parsed_as_json(
    audit_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    encoded_id = register_and_ingest(
        "unknown-json-like-extension",
        {"payload/data.custom": b"{malformed JSON-like content"},
        {"payload/data.custom": "future_kind"},
    )

    def unexpected_parse(*args, **kwargs):
        raise AssertionError("Unknown extensions must not be parsed as JSON.")

    monkeypatch.setattr("aqa_core.audit._check_json_syntax", unexpected_parse)
    run = start_run(encoded_id).json()

    assert not any(check["check_id"] == "json_syntax" for check in run["checks"])
    assert any(
        check["check_id"] == "content_format_not_assessed"
        and check["outcome"] == "not_assessed"
        for check in run["checks"]
    )


def test_json_integrity_failure_prevents_syntax_check(
    audit_database, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = b'{"value":"synthetic"}'
    encoded_id = register_and_ingest(
        "json-syntax-integrity-failure",
        {"config/settings.json": content},
        {"config/settings.json": "configuration"},
    )
    digest = hashlib.sha256(content).hexdigest()
    blob = tmp_path / "artifact-store" / "sha256" / digest[:2] / digest
    blob.write_bytes(b"corrupt JSON bytes")

    def unexpected_check(*args, **kwargs):
        raise AssertionError("JSON syntax check must not run after integrity failure.")

    monkeypatch.setattr("aqa_core.audit._check_json_syntax", unexpected_check)
    run = start_run(encoded_id).json()
    integrity = next(check for check in run["checks"] if check["check_id"] == "artifact_integrity")
    syntax = next(check for check in run["checks"] if check["check_id"] == "json_syntax")

    assert integrity["outcome"] == "failed"
    assert syntax["outcome"] == "not_assessed"
    assert syntax["execution_status"] == "not_run"


def test_json_values_are_not_returned_persisted_rendered_or_printed(
    audit_database, capsys: pytest.CaptureFixture[str]
) -> None:
    sentinel = "JSON_CONTENT_SENTINEL"
    encoded_id = register_and_ingest(
        "json-syntax-discarded-values",
        {"config/settings.json": json.dumps({"private_value": sentinel}).encode()},
        {"config/settings.json": "configuration"},
    )

    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "json_syntax")
    credential_scan = next(
        check for check in run["checks"] if check["check_id"] == "credential_pattern_scan"
    )
    with Session(audit_database) as session:
        persisted = session.get(AuditRunRecord, run["run_id"])
        assert persisted is not None
        serialized_persisted = json.dumps(persisted.results_json)
    report = request(
        "GET", f"/runs/{run['run_id']}/report", headers=auth_headers()
    ).text
    stdout = capsys.readouterr()
    outputs = (
        json.dumps(run),
        serialized_persisted,
        report,
        stdout.out,
        stdout.err,
    )

    assert result["outcome"] == "passed"
    assert credential_scan["outcome"] == "passed"
    assert "findings" not in credential_scan
    assert all(sentinel not in output for output in outputs)


def test_recognized_yaml_configuration_is_syntax_only_and_discards_values(
    audit_database, capsys: pytest.CaptureFixture[str]
) -> None:
    sentinel = "YAML_CONTENT_SENTINEL"
    content = (
        "metadata:\n"
        f"  name: {sentinel}\n"
        "spec:\n"
        "  domain: inferred-domain\n"
        f"private_value: {sentinel}\n"
    ).encode()
    encoded_id = register_and_ingest(
        "yaml-syntax-discarded-values",
        {"config/settings.yaml": content},
        {"config/settings.yaml": "configuration"},
        catalog_manifest={"domain": "catalog-domain"},
    )

    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "yaml_syntax")
    with Session(audit_database) as session:
        persisted = session.get(AuditRunRecord, run["run_id"])
        assert persisted is not None
        serialized_persisted = json.dumps(persisted.results_json)
    report = request(
        "GET", f"/runs/{run['run_id']}/report", headers=auth_headers()
    ).text
    stdout = capsys.readouterr()

    assert result["outcome"] == "passed"
    assert "parsed values were discarded" in result["summary"]
    assert run["profile"]["source"] == "catalog_metadata"
    assert run["profile"]["name"] is None
    assert run["profile"]["domain"] == "catalog-domain"
    assert all(
        sentinel not in output
        for output in (
            json.dumps(run),
            serialized_persisted,
            report,
            stdout.out,
            stdout.err,
        )
    )


def test_explicit_yaml_media_type_is_recognized(audit_database) -> None:
    encoded_id = register_and_ingest(
        "yaml-syntax-media-type",
        {"config/settings.data": b"enabled: true\n"},
        {"config/settings.data": "configuration"},
        media_types={"config/settings.data": "application/yaml; charset=utf-8"},
    )

    run = start_run(encoded_id).json()

    result = next(check for check in run["checks"] if check["check_id"] == "yaml_syntax")
    assert result["artifact_path"] == "config/settings.data"
    assert result["outcome"] == "passed"


@pytest.mark.parametrize(
    "content",
    [
        b"settings: [unterminated\n",
        b"settings: {mode: first}\n---\nsettings: {mode: second}\n",
        b"!!python/object/apply:os.system ['synthetic-only']\n",
    ],
)
def test_invalid_multidocument_and_python_tag_yaml_fail_generically(
    audit_database, content: bytes
) -> None:
    encoded_id = register_and_ingest(
        "yaml-syntax-invalid",
        {"config/settings.yml": content},
        {"config/settings.yml": "config"},
    )

    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "yaml_syntax")

    assert result["outcome"] == "failed"
    assert result["summary"] == "Recognized YAML artifact has invalid or unsupported syntax."
    assert result["error"] == "YAML syntax validation failed."
    assert content.decode("utf-8") not in json.dumps(run)


def test_invalid_utf8_yaml_is_not_assessed(audit_database) -> None:
    encoded_id = register_and_ingest(
        "yaml-syntax-invalid-utf8",
        {"config/settings.yaml": b"enabled: \xff\xfe\n"},
        {"config/settings.yaml": "configuration"},
    )

    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "yaml_syntax")

    assert result["outcome"] == "not_assessed"
    assert result["execution_status"] == "not_run"
    assert result["summary"] == (
        "Recognized YAML artifact is not valid UTF-8; syntax was not assessed."
    )


def test_oversized_yaml_is_not_parsed(audit_database, monkeypatch: pytest.MonkeyPatch) -> None:
    from aqa_core.audit import MAX_YAML_SYNTAX_BYTES

    content = b"".join(
        hashlib.sha256(index.to_bytes(4, "big")).digest()
        for index in range((MAX_YAML_SYNTAX_BYTES + 32) // 32)
    )
    encoded_id = register_and_ingest(
        "yaml-syntax-oversized",
        {"config/settings.yaml": content},
        {"config/settings.yaml": "configuration"},
    )

    def unexpected_parse(*args, **kwargs):
        raise AssertionError("Oversized YAML must not be parsed.")

    monkeypatch.setattr("aqa_core.audit.yaml.safe_load", unexpected_parse)
    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "yaml_syntax")

    assert result["outcome"] == "not_assessed"
    assert result["execution_status"] == "not_run"
    assert "1 MiB" in result["summary"]


def test_yaml_values_outside_bounded_tree_are_not_assessed(audit_database) -> None:
    content = ("root: " + "[" * 30 + "value" + "]" * 30 + "\n").encode()
    encoded_id = register_and_ingest(
        "yaml-syntax-unbounded-tree",
        {"config/settings.yaml": content},
        {"config/settings.yaml": "configuration"},
    )

    run = start_run(encoded_id).json()
    result = next(check for check in run["checks"] if check["check_id"] == "yaml_syntax")

    assert result["outcome"] == "not_assessed"
    assert result["execution_status"] == "not_run"
    assert result["summary"] == (
        "Recognized YAML artifact exceeds supported structure limits; syntax was not assessed."
    )


def test_unrecognized_yaml_like_opaque_content_is_not_parsed(
    audit_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    encoded_id = register_and_ingest(
        "yaml-like-opaque-content",
        {"config/settings.custom": b"metadata: {name: must-not-be-inferred}\n"},
        {"config/settings.custom": "configuration"},
    )

    def unexpected_parse(*args, **kwargs):
        raise AssertionError("Unrecognized opaque content must not be parsed as YAML.")

    monkeypatch.setattr("aqa_core.audit.yaml.safe_load", unexpected_parse)
    run = start_run(encoded_id).json()

    assert not any(check["check_id"] == "yaml_syntax" for check in run["checks"])
    assert run["profile"]["source"] == "catalog_metadata"
    assert run["profile"]["name"] is None
    assert any(
        check["check_id"] == "content_format_not_assessed"
        and check["outcome"] == "not_assessed"
        for check in run["checks"]
    )


def test_selected_agent_manifest_is_profiled_once_without_yaml_syntax_check(
    audit_database, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aqa_core import audit

    original_safe_load = audit.yaml.safe_load
    parse_count = 0

    def counting_safe_load(*args, **kwargs):
        nonlocal parse_count
        parse_count += 1
        return original_safe_load(*args, **kwargs)

    monkeypatch.setattr("aqa_core.audit.yaml.safe_load", counting_safe_load)
    encoded_id = register_and_ingest(
        "yaml-manifest-single-profile",
        {"agent.yaml": b"metadata: {name: synthetic-manifest}\n"},
        {"agent.yaml": "configuration"},
    )

    run = start_run(encoded_id).json()

    assert parse_count == 1
    assert [
        check["check_id"]
        for check in run["checks"]
        if check["artifact_path"] == "agent.yaml"
        and check["check_id"] in {"agent_manifest_profile", "yaml_syntax"}
    ] == ["agent_manifest_profile"]


def test_yaml_integrity_failure_prevents_syntax_parse(
    audit_database, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = b"enabled: true\n"
    encoded_id = register_and_ingest(
        "yaml-syntax-integrity-failure",
        {"config/settings.yaml": content},
        {"config/settings.yaml": "configuration"},
    )
    digest = hashlib.sha256(content).hexdigest()
    blob = tmp_path / "artifact-store" / "sha256" / digest[:2] / digest
    blob.write_bytes(b"corrupt YAML bytes")

    def unexpected_check(*args, **kwargs):
        raise AssertionError("YAML syntax check must not run after integrity failure.")

    monkeypatch.setattr("aqa_core.audit._check_yaml_syntax", unexpected_check)
    run = start_run(encoded_id).json()
    integrity = next(check for check in run["checks"] if check["check_id"] == "artifact_integrity")
    syntax = next(check for check in run["checks"] if check["check_id"] == "yaml_syntax")

    assert integrity["outcome"] == "failed"
    assert syntax["outcome"] == "not_assessed"
    assert syntax["execution_status"] == "not_run"


def test_unknown_kinds_and_extensions_are_not_assessed(audit_database) -> None:
    encoded_id = register_and_ingest(
        "unknown-artifact",
        {
            "data/payload.custom": b"opaque content",
            "tools/future.payload": b"not JSON and not declared as a tool schema",
        },
        {
            "data/payload.custom": "future_kind",
            "tools/future.payload": "future_kind",
        },
    )

    run = start_run(encoded_id).json()

    assert [check["outcome"] for check in run["checks"]] == [
        "passed",
        "not_assessed",
        "not_assessed",
        "passed",
        "not_assessed",
        "not_assessed",
    ]
    assert run["checks"][1]["applicability"] == "inapplicable"
    assert run["checks"][2]["applicability"] == "inapplicable"
    assert run["checks"][4]["applicability"] == "inapplicable"
    assert run["checks"][4]["check_id"] == "content_format_not_assessed"
    assert run["overall_outcome"] == "inconclusive"


def test_synthetic_aws_pattern_has_only_safe_path_and_line_evidence(
    audit_database, capsys: pytest.CaptureFixture[str]
) -> None:
    synthetic_marker = SYNTHETIC_AWS_ACCESS_KEY_ID
    artifact_path = "src/config.py"
    encoded_id = register_and_ingest(
        "credential-pattern-finding",
        {artifact_path: f"# Synthetic fixture\nAWS_ACCESS_KEY_ID = '{synthetic_marker}'\n".encode()},
        {artifact_path: "source_code"},
    )

    run = start_run(encoded_id).json()
    result = next(
        check
        for check in run["checks"]
        if check["check_id"] == "credential_pattern_scan"
    )

    assert result["outcome"] == "failed"
    assert result["summary"] == (
        "Unverified credential-pattern match detected; this does not confirm an active credential."
    )
    assert result["pattern_catalog_version"] == "1.0"
    assert result["artifact_path"] == artifact_path
    assert result["findings"] == [
        {"detector_id": "aws_access_key_id", "line_number": 2}
    ]

    serialized_run = json.dumps(run)
    with Session(audit_database) as session:
        persisted = session.get(AuditRunRecord, run["run_id"])
        assert persisted is not None
        serialized_persisted = json.dumps(persisted.results_json)
    report = request(
        "GET", f"/runs/{run['run_id']}/report", headers=auth_headers()
    ).text
    stdout = capsys.readouterr()
    for output in (serialized_run, serialized_persisted, report, stdout.out, stdout.err):
        assert synthetic_marker not in output
    assert "AKIA" not in serialized_run
    assert "aws_access_key_id" in report
    assert "línea 2" in report


def test_pem_begin_marker_is_reported_without_retaining_marker_or_content(
    audit_database,
) -> None:
    pem_marker = "-----BEGIN RSA " + "PRIVATE KEY-----"
    encoded_id = register_and_ingest(
        "pem-pattern-finding",
        {"keys/synthetic.pem": f"{pem_marker}\nsynthetic fixture only\n".encode()},
        {"keys/synthetic.pem": "unclassified"},
    )

    run = start_run(encoded_id).json()
    result = next(
        check
        for check in run["checks"]
        if check["check_id"] == "credential_pattern_scan"
    )

    assert result["outcome"] == "failed"
    assert result["findings"] == [
        {"detector_id": "private_key_pem_begin", "line_number": 1}
    ]
    assert pem_marker not in json.dumps(run)
    assert "synthetic fixture only" not in json.dumps(run)


def test_github_google_and_slack_catalogue_patterns_are_identified_safely(
    audit_database,
) -> None:
    synthetic_lines = [
        "ghp_" + "A" * 36,
        "github_pat_" + "B" * 20,
        "AIza" + "C" * 35,
        "xoxb-" + "1234567890",
    ]
    encoded_id = register_and_ingest(
        "credential-pattern-catalogue",
        {"docs/catalog.txt": ("\n".join(synthetic_lines) + "\n").encode()},
        {"docs/catalog.txt": "plain_text"},
    )

    run = start_run(encoded_id).json()
    result = next(
        check
        for check in run["checks"]
        if check["check_id"] == "credential_pattern_scan"
    )

    assert result["outcome"] == "failed"
    assert result["findings"] == [
        {"detector_id": "github_token", "line_number": 1},
        {"detector_id": "github_token", "line_number": 2},
        {"detector_id": "google_api_key", "line_number": 3},
        {"detector_id": "slack_token", "line_number": 4},
    ]
    serialized_run = json.dumps(run)
    assert all(value not in serialized_run for value in synthetic_lines)


def test_normal_text_has_no_listed_credential_pattern(audit_database) -> None:
    encoded_id = register_and_ingest(
        "credential-pattern-clear",
        {"docs/notes.txt": b"Ordinary documentation with no credential-shaped values.\n"},
        {"docs/notes.txt": "plain_text"},
    )

    run = start_run(encoded_id).json()
    result = next(
        check
        for check in run["checks"]
        if check["check_id"] == "credential_pattern_scan"
    )

    assert result["outcome"] == "passed"
    assert "findings" not in result
    assert "not exhaustive" in result["summary"]


def test_binary_unknown_oversize_and_invalid_utf8_are_not_assessed(
    audit_database,
) -> None:
    from aqa_core.audit import MAX_CREDENTIAL_SCAN_BYTES

    encoded_id = register_and_ingest(
        "credential-pattern-unassessed",
        {
            "recognized/binary.txt": b"text\x00binary",
            "unknown/data.payload": SYNTHETIC_AWS_ACCESS_KEY_ID.encode(),
            "recognized/large.txt": b"".join(
                hashlib.sha256(index.to_bytes(4, "big")).digest()
                for index in range((MAX_CREDENTIAL_SCAN_BYTES + 32) // 32)
            ),
            "recognized/invalid.txt": b"\xff\xfe",
        },
        {
            "recognized/binary.txt": "plain_text",
            "unknown/data.payload": "unclassified",
            "recognized/large.txt": "plain_text",
            "recognized/invalid.txt": "plain_text",
        },
    )

    run = start_run(encoded_id).json()
    scans = {
        check["artifact_path"]: check
        for check in run["checks"]
        if check["check_id"] == "credential_pattern_scan"
    }

    assert all(result["outcome"] == "not_assessed" for result in scans.values())
    assert scans["recognized/binary.txt"]["summary"] == (
        "Artifact contains binary or control data; patterns were not assessed."
    )
    assert scans["unknown/data.payload"]["applicability"] == "inapplicable"
    assert scans["recognized/large.txt"]["summary"] == (
        "Recognized text artifact exceeds the 1 MiB scan limit; patterns were not assessed."
    )
    assert scans["recognized/invalid.txt"]["summary"] == (
        "Artifact is not valid UTF-8 text; patterns were not assessed."
    )
    assert SYNTHETIC_AWS_ACCESS_KEY_ID not in json.dumps(run)


def test_integrity_failure_prevents_credential_scan(
    audit_database, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact_path = "src/config.txt"
    encoded_id = register_and_ingest(
        "credential-pattern-integrity-failure",
        {artifact_path: SYNTHETIC_AWS_ACCESS_KEY_ID.encode()},
        {artifact_path: "plain_text"},
    )
    digest = hashlib.sha256(SYNTHETIC_AWS_ACCESS_KEY_ID.encode()).hexdigest()
    blob = tmp_path / "artifact-store" / "sha256" / digest[:2] / digest
    blob.write_bytes(b"corrupt bytes")

    def unexpected_scan(*args, **kwargs):
        raise AssertionError("Credential scan must not run after integrity failure.")

    monkeypatch.setattr("aqa_core.audit._check_credential_patterns", unexpected_scan)
    run = start_run(encoded_id).json()
    integrity = next(
        check for check in run["checks"] if check["check_id"] == "artifact_integrity"
    )
    scan = next(
        check
        for check in run["checks"]
        if check["check_id"] == "credential_pattern_scan"
    )

    assert integrity["outcome"] == "failed"
    assert scan["outcome"] == "not_assessed"
    assert scan["execution_status"] == "not_run"
    assert SYNTHETIC_AWS_ACCESS_KEY_ID not in json.dumps(run)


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
