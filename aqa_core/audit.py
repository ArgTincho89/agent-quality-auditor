"""Deterministic, non-executing checks for ingested package artifacts."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from aqa_core.contracts import AgentPackage, ArtifactMetadata


SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
MARKDOWN_KINDS = {"markdown", "skill", "documentation"}
MARKDOWN_MEDIA_TYPES = {"text/markdown", "text/x-markdown"}


def build_audit_results(package: AgentPackage, storage_root: Path) -> dict[str, Any]:
    """Profile declared metadata, plan applicable checks, then run them safely."""
    profile = _profile_package(package)
    plan: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []

    for artifact in package.artifacts:
        candidates = _plan_artifact_checks(artifact)
        plan.append({"artifact_path": artifact.path, "checks": candidates})
        reference = {"artifact_path": artifact.path, "sha256": artifact.sha256}
        integrity = _check_integrity(artifact, storage_root, reference)
        checks.append(integrity)

        content_candidate = candidates[1]
        if content_candidate["applicability"] != "applicable":
            checks.append(
                _not_assessed(
                    artifact,
                    content_candidate["check_id"],
                    content_candidate["reason"],
                    reference,
                )
            )
        elif integrity["outcome"] != "passed":
            checks.append(
                _not_assessed(
                    artifact,
                    content_candidate["check_id"],
                    "Content was not inspected because artifact integrity did not pass.",
                    reference,
                )
            )
        elif content_candidate["check_id"] == "markdown_non_empty":
            checks.append(_check_markdown_non_empty(artifact, reference))
        else:
            checks.append(_check_tool_schema(artifact, storage_root, reference))

    outcomes = {check["outcome"] for check in checks}
    if "failed" in outcomes:
        overall_outcome = "failed"
    elif outcomes == {"passed"} and checks:
        overall_outcome = "passed"
    else:
        overall_outcome = "inconclusive"

    domain = profile["domain"] or "not declared"
    pipeline = [
        {
            "stage_id": "profile",
            "state": "completed",
            "summary": f"Profile uses explicit package metadata; domain: {domain}.",
        },
        {
            "stage_id": "plan",
            "state": "completed",
            "summary": f"Planned static checks for {len(package.artifacts)} inventory entries.",
        },
        {
            "stage_id": "deterministic_checks",
            "state": "completed",
            "summary": f"Completed {len(checks)} planned check results without executing package content.",
        },
        {
            "stage_id": "report",
            "state": "completed",
            "summary": "Static package preflight only; this is not a behavioral agent evaluation.",
        },
    ]
    return {
        "profile": profile,
        "plan": plan,
        "pipeline": pipeline,
        "checks": checks,
        "overall_state": "completed",
        "overall_outcome": overall_outcome,
        "summary": "Static package preflight completed; agent behavior was not evaluated.",
    }


def _profile_package(package: AgentPackage) -> dict[str, Any]:
    """Use only explicitly declared package/manifest metadata, never artifact text."""
    manifest_metadata = dict(package.manifest.model_extra or {}) if package.manifest else {}
    package_metadata = dict(package.model_extra or {})

    def declared(name: str) -> Any:
        if name in manifest_metadata:
            return manifest_metadata[name]
        return package_metadata.get(name)

    domain_value = declared("domain")
    domain = domain_value if isinstance(domain_value, str) else None
    capabilities_value = declared("capabilities")
    capabilities = (
        [value for value in capabilities_value if isinstance(value, str)]
        if isinstance(capabilities_value, list)
        else []
    )
    return {
        "domain": domain,
        "capabilities": capabilities,
        "source": "explicit manifest/package metadata only",
    }


def _plan_artifact_checks(artifact: ArtifactMetadata) -> list[dict[str, str]]:
    candidates = [
        {
            "check_id": "artifact_integrity",
            "applicability": "applicable",
            "reason": "Every inventory entry requires stored hash and size verification.",
        }
    ]
    kind = artifact.kind.strip().lower()
    media_type = (artifact.media_type or "").split(";", 1)[0].strip().lower()
    suffix = Path(artifact.path).suffix.lower()
    if kind == "tool_schema":
        candidates.append(
            {
                "check_id": "tool_schema_json_object",
                "applicability": "applicable",
                "reason": "The declared artifact kind is tool_schema; only JSON syntax and object shape are checked.",
            }
        )
    elif (
        kind in MARKDOWN_KINDS
        or media_type in MARKDOWN_MEDIA_TYPES
        or suffix in {".md", ".markdown"}
    ):
        candidates.append(
            {
                "check_id": "markdown_non_empty",
                "applicability": "applicable",
                "reason": "Artifact metadata identifies Markdown, skill, or documentation content.",
            }
        )
    else:
        candidates.append(
            {
                "check_id": "content_format_not_assessed",
                "applicability": "inapplicable",
                "reason": "Artifact kind and extension have no supported content check in this preflight.",
            }
        )
    return candidates


def _check_integrity(
    artifact: ArtifactMetadata, storage_root: Path, reference: dict[str, Any]
) -> dict[str, Any]:
    if (
        artifact.sha256 is None
        or SHA256_PATTERN.fullmatch(artifact.sha256) is None
        or artifact.size_bytes is None
        or artifact.size_bytes < 0
        or artifact.storage_key != f"sha256/{artifact.sha256[:2]}/{artifact.sha256}"
    ):
        return _check_result(
            artifact,
            "artifact_integrity",
            "failed",
            "unavailable",
            "Artifact content metadata is missing or invalid.",
            reference,
            error="Stored hash, size, or content-addressed key is invalid.",
        )

    root = storage_root.resolve()
    candidate = storage_root.joinpath(*artifact.storage_key.split("/"))
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(root)
        if candidate.is_symlink() or not resolved.is_file():
            raise OSError
        digest = hashlib.sha256()
        actual_size = 0
        with resolved.open("rb") as stored_file:
            while chunk := stored_file.read(64 * 1024):
                actual_size += len(chunk)
                digest.update(chunk)
    except (OSError, RuntimeError, ValueError):
        return _check_result(
            artifact,
            "artifact_integrity",
            "failed",
            "unavailable",
            "Stored artifact is missing or unavailable.",
            reference,
            error="The referenced blob could not be safely read.",
        )

    if actual_size != artifact.size_bytes or digest.hexdigest() != artifact.sha256:
        return _check_result(
            artifact,
            "artifact_integrity",
            "failed",
            "supported",
            "Stored blob does not match its recorded hash and size.",
            reference,
            error="Stored blob integrity verification failed.",
        )
    return _check_result(
        artifact,
        "artifact_integrity",
        "passed",
        "supported",
        "Stored blob hash and size match package metadata.",
        reference,
    )


def _check_markdown_non_empty(
    artifact: ArtifactMetadata, reference: dict[str, Any]
) -> dict[str, Any]:
    if artifact.size_bytes == 0:
        return _check_result(
            artifact,
            "markdown_non_empty",
            "failed",
            "supported",
            "Markdown, skill, or documentation artifact is empty.",
            reference,
            error="Expected at least one stored byte.",
        )
    return _check_result(
        artifact,
        "markdown_non_empty",
        "passed",
        "supported",
        "Markdown, skill, or documentation artifact contains bytes.",
        reference,
    )


def _check_tool_schema(
    artifact: ArtifactMetadata, storage_root: Path, reference: dict[str, Any]
) -> dict[str, Any]:
    try:
        content = _read_verified_blob(artifact, storage_root)
        parsed = json.loads(content.decode("utf-8"), parse_constant=_reject_non_json_constant)
    except (OSError, RuntimeError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return _check_result(
            artifact,
            "tool_schema_json_object",
            "failed",
            "supported",
            "Tool schema is not valid UTF-8 JSON.",
            reference,
            error="JSON parsing failed.",
        )
    if not isinstance(parsed, dict):
        return _check_result(
            artifact,
            "tool_schema_json_object",
            "failed",
            "supported",
            "Tool schema JSON must have a top-level object.",
            reference,
            error="Parsed JSON top-level value is not an object.",
        )
    return _check_result(
        artifact,
        "tool_schema_json_object",
        "passed",
        "supported",
        "Tool schema is UTF-8 JSON with a top-level object; contents were not interpreted.",
        reference,
    )


def _reject_non_json_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def _read_verified_blob(artifact: ArtifactMetadata, storage_root: Path) -> bytes:
    """Read a supported artifact only after resolving its validated storage key."""
    if (
        artifact.sha256 is None
        or SHA256_PATTERN.fullmatch(artifact.sha256) is None
        or artifact.storage_key != f"sha256/{artifact.sha256[:2]}/{artifact.sha256}"
    ):
        raise ValueError("Invalid storage metadata")
    root = storage_root.resolve()
    candidate = storage_root.joinpath(*artifact.storage_key.split("/"))
    resolved = candidate.resolve(strict=True)
    resolved.relative_to(root)
    if candidate.is_symlink() or not resolved.is_file():
        raise OSError("Unavailable blob")
    content = resolved.read_bytes()
    if len(content) != artifact.size_bytes or hashlib.sha256(content).hexdigest() != artifact.sha256:
        raise ValueError("Blob changed after integrity verification")
    return content


def _not_assessed(
    artifact: ArtifactMetadata,
    check_id: str,
    reason: str,
    reference: dict[str, Any],
) -> dict[str, Any]:
    return _check_result(
        artifact,
        check_id,
        "not_assessed",
        "unavailable",
        reason,
        reference,
        applicability="inapplicable" if check_id == "content_format_not_assessed" else "applicable",
        execution_status="not_run",
    )


def _check_result(
    artifact: ArtifactMetadata,
    check_id: str,
    outcome: str,
    evidence_mode: str,
    summary: str,
    reference: dict[str, Any],
    *,
    error: str | None = None,
    applicability: str = "applicable",
    execution_status: str = "completed",
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "artifact_path": artifact.path,
        "artifact_sha256": artifact.sha256,
        "check_id": check_id,
        "applicability": applicability,
        "execution_status": execution_status,
        "outcome": outcome,
        "evidence_mode": evidence_mode,
        "evidence_refs": [reference],
        "summary": summary,
    }
    if error is not None:
        result["error"] = error
    return result
