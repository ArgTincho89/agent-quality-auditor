import asyncio
import hashlib
import io
import json
import stat
import struct
import zipfile
from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from aqa_api.main import app, get_database_session
from aqa_core.artifact_ingestion import IngestionError, canonical_archive_path
from aqa_core.persistence import Base


API_TOKEN = "test-only-ingestion-token"
API_PATH = "/packages/ingestion-agent/versions/1.0/artifacts"


@pytest.fixture
def ingestion_env(tmp_path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    monkeypatch.setenv("AQA_API_TOKEN", API_TOKEN)
    monkeypatch.setenv("AQA_ARTIFACT_DIR", str(tmp_path / "artifact-store"))
    for name in (
        "AQA_MAX_ARTIFACT_BYTES",
        "AQA_MAX_PACKAGE_BYTES",
        "AQA_MAX_COMPRESSED_BYTES",
        "AQA_MAX_ARTIFACT_COUNT",
        "AQA_MAX_COMPRESSION_RATIO",
    ):
        monkeypatch.delenv(name, raising=False)

    def override_database_session() -> Iterator[Session]:
        with Session(engine) as session:
            try:
                yield session
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_database_session] = override_database_session
    yield
    app.dependency_overrides.pop(get_database_session, None)
    engine.dispose()


def send(method: str, path: str, *, content: bytes = b"", headers=None) -> httpx.Response:
    async def perform() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path, content=content, headers=headers)

    return asyncio.run(perform())


def auth_headers(content_type: str = "application/zip") -> dict[str, str]:
    return {"X-AQA-API-Key": API_TOKEN, "Content-Type": content_type}


def register_package(paths: list[str] | None = None, *, version: str = "1.0") -> httpx.Response:
    paths = paths if paths is not None else ["instructions/skill.md", "config/opaque.unknown"]
    payload = {
        "package_id": "ingestion-agent",
        "version": version,
        "artifacts": [{"path": path, "kind": "unclassified"} for path in paths],
    }

    async def perform() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.post("/packages", json=payload, headers={"X-AQA-API-Key": API_TOKEN})

    return asyncio.run(perform())


def make_zip(files: list[tuple[str, bytes]], *, attributes: dict[str, int] | None = None) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, content in files:
            info = zipfile.ZipInfo(path)
            info.compress_type = zipfile.ZIP_DEFLATED
            if attributes and path in attributes:
                info.create_system = 3
                info.external_attr = attributes[path]
            archive.writestr(info, content)
    return stream.getvalue()


def make_encrypted_header(archive: bytes) -> bytes:
    encrypted = bytearray(archive)
    local = encrypted.index(b"PK\x03\x04")
    local_flags = struct.unpack_from("<H", encrypted, local + 6)[0]
    struct.pack_into("<H", encrypted, local + 6, local_flags | 1)
    central = encrypted.index(b"PK\x01\x02")
    central_flags = struct.unpack_from("<H", encrypted, central + 8)[0]
    struct.pack_into("<H", encrypted, central + 8, central_flags | 1)
    return bytes(encrypted)


def ingest(body: bytes, *, path: str = API_PATH, content_type: str = "application/zip") -> httpx.Response:
    return send("POST", path, content=body, headers=auth_headers(content_type))


def test_ingestion_stores_opaque_files_and_returns_reproducible_hashes(
    ingestion_env: None, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert register_package().status_code == 201
    contents = {
        "instructions/skill.md": b"# Skill\nDo not execute this text.",
        "config/opaque.unknown": b"opaque bytes \x00\x01",
    }
    body = make_zip(list(contents.items()))

    first = ingest(body)
    again = ingest(body)

    assert first.status_code == again.status_code == 200
    assert first.json() == again.json()
    response = first.json()
    expected_hashes = {path: hashlib.sha256(value).hexdigest() for path, value in contents.items()}
    assert {item["path"]: item["sha256"] for item in response["artifacts"]} == expected_hashes
    assert {item["path"]: item["size_bytes"] for item in response["artifacts"]} == {
        path: len(value) for path, value in contents.items()
    }
    rows = [[path, expected_hashes[path], len(contents[path])] for path in sorted(contents)]
    expected_fingerprint = hashlib.sha256(
        json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert response["package_fingerprint"] == expected_fingerprint
    for item in response["artifacts"]:
        assert item["storage_key"] == f"sha256/{item['sha256'][:2]}/{item['sha256']}"
        blob = tmp_path / "artifact-store" / "sha256" / item["sha256"][:2] / item["sha256"]
        assert blob.read_bytes() == contents[item["path"]]
    assert not (tmp_path / "artifact-store" / "instructions").exists()
    assert not (tmp_path / "artifact-store" / "config").exists()


def test_changed_content_conflicts_and_missing_package_is_not_found(
    ingestion_env: None,
) -> None:
    missing = ingest(make_zip([("instructions/skill.md", b"a"), ("config/opaque.unknown", b"b")]), path="/packages/missing/versions/1/artifacts")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Package version not found."}
    assert register_package().status_code == 201

    first = ingest(make_zip([("instructions/skill.md", b"a"), ("config/opaque.unknown", b"b")]))
    changed = ingest(make_zip([("instructions/skill.md", b"changed"), ("config/opaque.unknown", b"b")]))

    assert first.status_code == 200
    assert changed.status_code == 409
    assert changed.json() == {"detail": "Package version already has different artifact bytes."}


def test_authentication_and_content_type_are_enforced(ingestion_env: None) -> None:
    assert register_package().status_code == 201
    body = make_zip([("instructions/skill.md", b"a"), ("config/opaque.unknown", b"b")])
    denied = send("POST", API_PATH, content=body, headers={"Content-Type": "application/zip"})
    unsupported = ingest(body, content_type="multipart/form-data")
    missing_content_type = send(
        "POST", API_PATH, content=body, headers={"X-AQA-API-Key": API_TOKEN}
    )
    assert denied.status_code == 401
    assert unsupported.status_code == missing_content_type.status_code == 415


@pytest.mark.parametrize(
    "body",
    [b"not a zip", b"", make_zip([("folder/", b"")])],
    ids=["malformed", "empty", "directory-only"],
)
def test_invalid_or_empty_archives_are_rejected(ingestion_env: None, body: bytes) -> None:
    assert register_package().status_code == 201
    response = ingest(body)
    assert response.status_code == 422
    assert "detail" in response.json()
    assert "C:\\" not in response.text


@pytest.mark.parametrize(
    "archive_path",
    ["../escape", "/absolute", "C:/drive", "folder\\backslash", "control\x01name"],
)
def test_unsafe_archive_paths_are_rejected(ingestion_env: None, archive_path: str) -> None:
    assert register_package([archive_path]).status_code == 201
    response = ingest(make_zip([(archive_path, b"x")]))
    assert response.status_code == 422


def test_nul_byte_in_raw_zip_path_is_rejected(ingestion_env: None) -> None:
    assert register_package(["safe"]).status_code == 201
    archive = make_zip([("safe", b"x")]).replace(b"safe", b"\x00afe")
    response = ingest(archive)
    assert response.status_code == 422
    with pytest.raises(IngestionError):
        canonical_archive_path("safe\x00path")


def test_empty_registered_inventory_cannot_be_ingested(ingestion_env: None) -> None:
    assert register_package([]).status_code == 201
    response = ingest(b"not a zip")
    assert response.status_code == 422
    assert response.json() == {"detail": "Package artifact inventory must not be empty."}


def test_duplicate_case_colliding_and_symlink_entries_are_rejected(
    ingestion_env: None,
) -> None:
    assert register_package(["instructions/skill.md"]).status_code == 201
    with pytest.warns(UserWarning, match="Duplicate name"):
        duplicate = make_zip([("instructions/skill.md", b"a"), ("instructions/skill.md", b"b")])
    assert ingest(duplicate).status_code == 422

    assert register_package(["instructions/skill.md", "instructions/SKILL.md"], version="2").status_code == 201
    collision = make_zip([("instructions/skill.md", b"a"), ("instructions/SKILL.md", b"b")])
    assert ingest(collision, path="/packages/ingestion-agent/versions/2/artifacts").status_code == 422

    assert register_package(["link"], version="3").status_code == 201
    symlink = make_zip([("link", b"target")], attributes={"link": (stat.S_IFLNK | 0o777) << 16})
    assert ingest(symlink, path="/packages/ingestion-agent/versions/3/artifacts").status_code == 422


def test_encrypted_entries_inventory_mismatch_and_unregistered_content_are_rejected(
    ingestion_env: None,
) -> None:
    assert register_package().status_code == 201
    encrypted = make_encrypted_header(
        make_zip([("instructions/skill.md", b"a"), ("config/opaque.unknown", b"b")])
    )
    assert ingest(encrypted).status_code == 422
    mismatch = make_zip([("instructions/skill.md", b"a"), ("other.txt", b"b")])
    assert ingest(mismatch).status_code == 422


def test_configured_compressed_per_artifact_total_and_entry_limits(
    ingestion_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert register_package().status_code == 201
    body = make_zip([("instructions/skill.md", b"12345"), ("config/opaque.unknown", b"b")])
    monkeypatch.setenv("AQA_MAX_COMPRESSED_BYTES", str(len(body) - 1))
    assert ingest(body).status_code == 413

    monkeypatch.setenv("AQA_MAX_COMPRESSED_BYTES", "100000")
    monkeypatch.setenv("AQA_MAX_ARTIFACT_BYTES", "4")
    assert ingest(body).status_code == 413

    monkeypatch.setenv("AQA_MAX_ARTIFACT_BYTES", "100")
    monkeypatch.setenv("AQA_MAX_PACKAGE_BYTES", "5")
    total_body = make_zip([("instructions/skill.md", b"123"), ("config/opaque.unknown", b"456")])
    assert ingest(total_body).status_code == 413

    monkeypatch.setenv("AQA_MAX_PACKAGE_BYTES", "100")
    monkeypatch.setenv("AQA_MAX_ARTIFACT_COUNT", "1")
    assert ingest(total_body).status_code == 413


def test_invalid_limit_configuration_is_stable_and_does_not_expose_values(
    ingestion_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert register_package().status_code == 201
    monkeypatch.setenv("AQA_MAX_ARTIFACT_BYTES", "not-a-number")
    response = ingest(make_zip([("instructions/skill.md", b"a"), ("config/opaque.unknown", b"b")]))
    assert response.status_code == 503
    assert response.json() == {"detail": "Artifact ingestion configuration is invalid."}


def test_compression_ratio_limit_is_enforced(ingestion_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    assert register_package(["instructions/skill.md"]).status_code == 201
    monkeypatch.setenv("AQA_MAX_COMPRESSION_RATIO", "2")
    compressed = make_zip([("instructions/skill.md", b"A" * 10_000)])
    response = ingest(compressed)
    assert response.status_code == 413


def test_content_is_never_executed_during_ingestion(ingestion_env: None, tmp_path) -> None:
    assert register_package(["payload.py"]).status_code == 201
    marker = tmp_path / "executed.txt"
    code = f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n".encode()
    response = ingest(make_zip([("payload.py", code)]))
    assert response.status_code == 200
    assert not marker.exists()


def test_database_failure_leaves_only_unreferenced_content_addressed_blobs(
    ingestion_env: None, tmp_path
) -> None:
    assert register_package(["payload.bin"]).status_code == 201
    body = make_zip([("payload.bin", b"verified bytes")])

    def fail_commit(session: Session) -> None:
        raise SQLAlchemyError("simulated persistence failure")

    event.listen(Session, "before_commit", fail_commit)
    try:
        failed = ingest(body)
    finally:
        if event.contains(Session, "before_commit", fail_commit):
            event.remove(Session, "before_commit", fail_commit)

    stored = send(
        "GET",
        "/packages/ingestion-agent/versions/1.0",
        headers={"X-AQA-API-Key": API_TOKEN},
    )
    blob_files = list((tmp_path / "artifact-store" / "sha256").glob("*/*"))
    assert failed.status_code == 503
    assert "simulated persistence failure" not in failed.text
    assert stored.status_code == 200
    assert "package_fingerprint" not in stored.json()
    assert "sha256" not in stored.json()["artifacts"][0]
    assert len(blob_files) == 1
