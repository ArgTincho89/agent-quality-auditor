"""Run an isolated local acceptance demo for package registration and ZIP ingestion."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from sqlalchemy import text
from sqlalchemy.engine import URL


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIRECTORY = PROJECT_ROOT / "data"
ENVIRONMENT_KEYS = (
    "DATABASE_URL",
    "AQA_API_TOKEN",
    "AQA_ARTIFACT_DIR",
    "AQA_MAX_ARTIFACT_BYTES",
    "AQA_MAX_PACKAGE_BYTES",
    "AQA_MAX_COMPRESSED_BYTES",
    "AQA_MAX_ARTIFACT_COUNT",
    "AQA_MAX_COMPRESSION_RATIO",
)


def demo_bundles() -> list[tuple[dict[str, object], dict[str, bytes]]]:
    """Return synthetic package metadata and opaque artifact bytes."""
    bundles: list[tuple[dict[str, object], dict[str, bytes]]] = [
        (
            {
                "package_id": "demo-software-agent",
                "version": "1.0.0",
                "manifest": {"domain": "software_development", "synthetic": True},
            },
            {
                "agent.yaml": (
                    b"metadata:\n  name: synthetic-software-agent\n  version: '1.0.0'\n"
                    b"  team: demo\nspec:\n  purpose: Review synthetic code examples\n"
                    b"  framework: local\n  autonomy: supervised\n"
                    b"  domain: software_development\n  capabilities: [review, summarize]\n"
                    b"  tools_count: 1\n"
                ),
                "skills/code-review/SKILL.md": (
                    b"# Synthetic review skill\nReview supplied examples and summarize findings.\n"
                ),
                "instructions/review.md": (
                    b"# Demo instructions\nUse only the synthetic input provided for this demo.\n"
                ),
                "tools/search.schema.json": (
                    b'{"name":"search","type":"object","properties":{"query":{"type":"string"}}}'
                ),
            },
        ),
        (
            {
                "package_id": "demo-dental-secretary",
                "version": "1.0.0",
                "manifest": {
                    "domain": "dental_clinic_administration",
                    "synthetic": True,
                    "patient_data_included": False,
                },
            },
            {
                "agent.yaml": (
                    b"metadata:\n  name: synthetic-dental-secretary\n  version: '1.0.0'\n"
                    b"  team: demo\nspec:\n  purpose: Schedule fictional appointments\n"
                    b"  framework: local\n  autonomy: supervised\n"
                    b"  domain: dental_clinic_administration\n"
                    b"  capabilities: [schedule, answer_questions]\n  tools_count: 1\n"
                ),
                "skills/appointments/SKILL.md": (
                    b"# Synthetic appointment skill\nUse a fictional schedule for this demonstration.\n"
                ),
                "policies/clinic.md": (
                    b"# Synthetic clinic policy\nRefer scheduling questions to clinic staff.\n"
                ),
                "tools/availability.schema.json": (
                    b'{"name":"check_availability","type":"object","properties":{"day":{"type":"string"}}}'
                ),
            },
        ),
    ]
    for package, files in bundles:
        package["artifacts"] = [
            {
                "path": path,
                "kind": artifact_kind(path),
                "media_type": media_type(path),
            }
            for path in files
        ]
    return bundles


def artifact_kind(path: str) -> str:
    if path.endswith("SKILL.md"):
        return "skill"
    if path.endswith(".md"):
        return "documentation"
    if path == "agent.yaml":
        return "agent_manifest"
    if path.endswith(".yaml"):
        return "configuration"
    return "tool_schema"


def media_type(path: str) -> str:
    if path.endswith(".md"):
        return "text/markdown"
    if path.endswith(".yaml"):
        return "application/yaml"
    return "application/json"


def build_zip(files: dict[str, bytes]) -> bytes:
    archive_bytes = io.BytesIO()
    with zipfile.ZipFile(archive_bytes, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    return archive_bytes.getvalue()


def expected_hashes(files: dict[str, bytes]) -> dict[str, str]:
    return {path: hashlib.sha256(content).hexdigest() for path, content in files.items()}


def expected_fingerprint(files: dict[str, bytes], hashes: dict[str, str]) -> str:
    rows = [[path, hashes[path], len(files[path])] for path in sorted(files)]
    canonical = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


async def exercise_api(api, token: str, artifact_directory: Path) -> None:
    transport = httpx.ASGITransport(app=api.app)
    headers = {"X-AQA-API-Key": token}
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://aqa-demo.local",
        timeout=30.0,
    ) as client:
        for package, files in demo_bundles():
            package_id = str(package["package_id"])
            version = str(package["version"])
            registered = await client.post("/packages", json=package, headers=headers)
            if registered.status_code != 201:
                raise RuntimeError(f"Package registration returned HTTP {registered.status_code}.")
            registered_data = registered.json()
            if {item["path"] for item in registered_data["artifacts"]} != set(files):
                raise RuntimeError("Registered artifact inventory did not match the demo bundle.")

            uploaded = await client.post(
                f"/packages/{package_id}/versions/{version}/artifacts",
                content=build_zip(files),
                headers={**headers, "Content-Type": "application/zip"},
            )
            if uploaded.status_code != 200:
                raise RuntimeError(f"Artifact upload returned HTTP {uploaded.status_code}.")

            retrieved = await client.get(
                f"/packages/{package_id}/versions/{version}", headers=headers
            )
            if retrieved.status_code != 200:
                raise RuntimeError(f"Package retrieval returned HTTP {retrieved.status_code}.")

            stored_data = uploaded.json()
            retrieved_data = retrieved.json()
            hashes = expected_hashes(files)
            fingerprint = expected_fingerprint(files, hashes)
            if retrieved_data.get("manifest") != package.get("manifest"):
                raise RuntimeError("Retrieved manifest did not match the registered package.")
            if (
                stored_data.get("package_fingerprint") != fingerprint
                or retrieved_data.get("package_fingerprint") != fingerprint
            ):
                raise RuntimeError("API package fingerprint did not match independently computed hash.")

            stored_artifacts = {item["path"]: item for item in stored_data["artifacts"]}
            retrieved_artifacts = {item["path"]: item for item in retrieved_data["artifacts"]}
            if set(stored_artifacts) != set(files) or set(retrieved_artifacts) != set(files):
                raise RuntimeError("An expected artifact was missing after upload or retrieval.")
            for path, content in files.items():
                artifact = retrieved_artifacts[path]
                digest = hashes[path]
                expected_key = f"sha256/{digest[:2]}/{digest}"
                blob_path = artifact_directory / "sha256" / digest[:2] / digest
                if (
                    artifact.get("sha256") != digest
                    or artifact.get("size_bytes") != len(content)
                    or artifact.get("storage_key") != expected_key
                    or stored_artifacts[path] != artifact
                    or not blob_path.is_file()
                    or hashlib.sha256(blob_path.read_bytes()).hexdigest() != digest
                ):
                    raise RuntimeError("Artifact hash, metadata, or stored blob did not verify.")

            run_response = await client.post(
                f"/packages/{package_id}/versions/{version}/runs", headers=headers
            )
            if run_response.status_code != 201:
                raise RuntimeError("Static package preflight did not complete successfully.")
            run = run_response.json()
            expected_manifest_path = "agent.yaml"
            if (
                run["profile"].get("source") != "uploaded_manifest"
                or run["profile"].get("artifact_path") != expected_manifest_path
            ):
                raise RuntimeError("Audit profile was not derived from the uploaded agent manifest.")
            report = await client.get(f"/runs/{run['run_id']}/report", headers=headers)
            if (
                report.status_code != 200
                or "uploaded_manifest" not in report.text
                or expected_manifest_path not in report.text
            ):
                raise RuntimeError("Static report did not identify its file-derived profile source.")

            print(
                f"{package_id}@{version}: {len(files)} artifacts; "
                f"fingerprint {fingerprint}; file profile {expected_manifest_path}; "
                "registration/upload/retrieval/preflight OK"
            )


def main() -> int:
    DATA_DIRECTORY.mkdir(parents=True, exist_ok=True)
    prior_environment = {key: os.environ.get(key) for key in ENVIRONMENT_KEYS}
    database_engine = None
    try:
        with tempfile.TemporaryDirectory(prefix="aqa-phase-07-", dir=DATA_DIRECTORY) as temp_root:
            temporary_directory = Path(temp_root)
            database_path = temporary_directory / "demo.sqlite3"
            artifact_directory = temporary_directory / "artifacts"
            token = secrets.token_urlsafe(32)
            demo_environment = {
                "DATABASE_URL": URL.create(
                    "sqlite+pysqlite", database=str(database_path)
                ).render_as_string(hide_password=False),
                "AQA_API_TOKEN": token,
                "AQA_ARTIFACT_DIR": str(artifact_directory),
                "AQA_MAX_ARTIFACT_BYTES": str(1024 * 1024),
                "AQA_MAX_PACKAGE_BYTES": str(4 * 1024 * 1024),
                "AQA_MAX_COMPRESSED_BYTES": str(4 * 1024 * 1024),
                "AQA_MAX_ARTIFACT_COUNT": "32",
                "AQA_MAX_COMPRESSION_RATIO": "1000",
            }
            try:
                os.environ.update(demo_environment)

                from alembic import command
                from alembic.config import Config

                import aqa_api.main as api

                database_engine = api.session_factory.kw["bind"]
                alembic_config = Config(str(PROJECT_ROOT / "alembic.ini"))
                alembic_config.set_main_option("sqlalchemy.url", demo_environment["DATABASE_URL"])
                command.upgrade(alembic_config, "base")
                command.upgrade(alembic_config, "head")

                with database_engine.connect() as connection:
                    migration_revision = connection.scalar(text("SELECT version_num FROM alembic_version"))
                if migration_revision != "0003_audit_runs":
                    raise RuntimeError("Temporary database migrations did not reach head.")
                if not database_path.is_file():
                    raise RuntimeError("Expected isolated SQLite database was not created.")

                print("Migrations: base -> head (0003_audit_runs) OK")
                asyncio.run(exercise_api(api, token, artifact_directory))
                return 0
            finally:
                try:
                    if database_engine is not None:
                        database_engine.dispose()
                finally:
                    for key, value in prior_environment.items():
                        if value is None:
                            os.environ.pop(key, None)
                        else:
                            os.environ[key] = value
    except Exception as error:
        print(f"Demo failed ({type(error).__name__}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
