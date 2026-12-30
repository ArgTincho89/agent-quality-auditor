"""Deterministic, non-executing checks for ingested package artifacts."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from aqa_core.artifact_ingestion import IngestionError, canonical_archive_path
from aqa_core.contracts import AgentPackage, ArtifactMetadata
from aqa_core.behaviour import ChatProvider, provider_from_environment, run_behaviour
from aqa_core.quality import BundleEvidence, Progress, build_view, score_quality


SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
MARKDOWN_KINDS = {"markdown", "skill", "documentation"}
MARKDOWN_MEDIA_TYPES = {"text/markdown", "text/x-markdown"}
TEXT_ARTIFACT_KINDS = MARKDOWN_KINDS | {
    "agent_manifest",
    "configuration",
    "config",
    "plain_text",
    "source_code",
    "text",
    "tool_schema",
}
TEXT_ARTIFACT_EXTENSIONS = {
    ".bash", ".bat", ".c", ".cc", ".cfg", ".conf", ".cpp", ".cs", ".css",
    ".env", ".go", ".h", ".hpp", ".htm", ".html", ".ini", ".java", ".js",
    ".json", ".jsonc", ".jsonl", ".jsx", ".key", ".kt", ".kts", ".markdown", ".md",
    ".pem", ".php", ".properties", ".ps1", ".py", ".rb", ".rs", ".sh", ".sql",
    ".text", ".toml", ".ts", ".tsx", ".txt", ".xml", ".yaml", ".yml", ".zsh",
}
TEXT_ARTIFACT_MEDIA_TYPES = {
    "application/json",
    "application/javascript",
    "application/toml",
    "application/xml",
    "application/x-pem-file",
    "application/x-yaml",
    "application/yaml",
}
YAML_SYNTAX_MEDIA_TYPES = {
    "application/x-yaml",
    "application/yaml",
    "text/x-yaml",
    "text/yaml",
}
TEXT_ARTIFACT_BASENAMES = {
    ".bashrc",
    ".dockerignore",
    ".gitignore",
    ".zshrc",
    "dockerfile",
    "justfile",
    "makefile",
    "procfile",
}
MAX_CREDENTIAL_SCAN_BYTES = 1024 * 1024
MAX_JSON_SYNTAX_BYTES = 1024 * 1024
MAX_YAML_SYNTAX_BYTES = 1024 * 1024
CREDENTIAL_PATTERN_CATALOG_VERSION = "1.0"
CREDENTIAL_PATTERNS = (
    ("private_key_pem_begin", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")),
    ("aws_access_key_id", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b")),
)
CREDENTIAL_PATTERN_DETECTOR_IDS = frozenset(
    detector_id for detector_id, _ in CREDENTIAL_PATTERNS
)
MAX_MANIFEST_BYTES = 1024 * 1024
MAX_MANIFEST_DEPTH = 24
MAX_MANIFEST_NODES = 10_000
MAX_MANIFEST_REFERENCE_RESULTS = 1_000
MAX_QUALITY_TEXT_BYTES = 1024 * 1024
MAX_QUALITY_TOTAL_TEXT_BYTES = 16 * 1024 * 1024
FRONTMATTER_FIELDS = ("name", "description", "tools", "allowed-tools", "model")
PROFILE_FIELDS = (
    "name",
    "version",
    "team",
    "purpose",
    "framework",
    "autonomy",
    "domain",
    "capabilities",
    "tools_count",
)
STRING_PROFILE_FIELDS = set(PROFILE_FIELDS) - {"capabilities", "tools_count"}


def build_audit_results(
    package: AgentPackage,
    storage_root: Path,
    progress: Progress | None = None,
    provider: ChatProvider | None = None,
    llm_consent: bool = False,
) -> dict[str, Any]:
    """Profile declared metadata, plan applicable checks, then run them safely.

    ``progress`` receives one event per finished stage and per scored aspect, in order.
    """
    plan: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    integrity_by_path: dict[str, dict[str, Any]] = {}

    for artifact in package.artifacts:
        candidates = _plan_artifact_checks(artifact)
        plan.append({"artifact_path": artifact.path, "checks": candidates})
        reference = {"artifact_path": artifact.path, "sha256": artifact.sha256}
        integrity = _check_integrity(artifact, storage_root, reference)
        integrity_by_path[artifact.path] = integrity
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
        elif content_candidate["check_id"] == "agent_manifest_profile":
            pass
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
        elif content_candidate["check_id"] == "json_syntax":
            checks.append(_check_json_syntax(artifact, storage_root, reference))
        else:
            checks.append(_check_tool_schema(artifact, storage_root, reference))

        credential_candidate = candidates[2]
        if credential_candidate["applicability"] != "applicable":
            checks.append(
                _not_assessed(
                    artifact,
                    credential_candidate["check_id"],
                    credential_candidate["reason"],
                    reference,
                    applicability="inapplicable",
                )
            )
        elif integrity["outcome"] != "passed":
            checks.append(
                _not_assessed(
                    artifact,
                    credential_candidate["check_id"],
                    "Artifact content was not scanned because integrity did not pass.",
                    reference,
                )
            )
        else:
            checks.append(_check_credential_patterns(artifact, storage_root, reference))

        yaml_candidate = next(
            (
                candidate
                for candidate in candidates
                if candidate["check_id"] == "yaml_syntax"
            ),
            None,
        )
        if yaml_candidate is not None:
            if integrity["outcome"] != "passed":
                checks.append(
                    _not_assessed(
                        artifact,
                        "yaml_syntax",
                        "YAML content was not inspected because artifact integrity did not pass.",
                        reference,
                    )
                )
            else:
                checks.append(_check_yaml_syntax(artifact, storage_root, reference))

    profile, manifest_checks, manifest_document = _profile_package(
        package, storage_root, integrity_by_path
    )
    checks.extend(manifest_checks)
    if progress:
        passed = sum(1 for check in checks if check["outcome"] == "passed")
        progress({"type": "stage", "id": "checks", "value": f"{passed}/{len(checks)}", "unit": "pasaron",
                  "bullets": _check_bullets(checks, integrity_by_path)})
        progress({"type": "stage", "id": "profile", "value": "yaml" if profile.get("artifact_path") else "—",
                  "unit": "manifiesto", "bullets": _profile_bullets(profile)})

    evidence = _quality_evidence(package, storage_root, integrity_by_path, checks, manifest_document)
    quality = score_quality(evidence, progress)
    if provider is None:
        provider, provider_reason = provider_from_environment(llm_consent)
    else:
        provider_reason = ""
    behaviour = run_behaviour(build_view(evidence), provider, provider_reason, progress)
    if progress:
        progress({"type": "risk", "risk": quality["risk"], "blockers": quality["blockers"]})

    outcomes = {check["outcome"] for check in checks}
    if "failed" in outcomes:
        overall_outcome = "failed"
    elif outcomes == {"passed"} and checks:
        overall_outcome = "passed"
    else:
        overall_outcome = "inconclusive"

    domain = "declared" if "domain" in profile["declared_fields"] else "not declared"
    pipeline = [
        {
            "stage_id": "profile",
            "state": "completed",
            "summary": f"Profile source: {profile['source']}; domain: {domain}.",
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
            "stage_id": "quality_scoring",
            "state": "completed",
            "summary": (
                f"Scored {quality['overall']['scored_dimensions']} quality aspects from files; "
                f"{len(quality['requires_execution'])} require running the agent."
            ),
        },
        {
            "stage_id": "behaviour",
            "state": "completed" if behaviour["status"] == "executed" else "not_run",
            "summary": (
                f"Ran {behaviour['case_count']} behavioural cases with {behaviour['provider']}."
                if behaviour["status"] == "executed"
                else f"Prepared {behaviour['case_count']} behavioural cases; not run: {behaviour['reason']}"
            ),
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
        "quality": quality,
        "behaviour": behaviour,
        "overall_state": "completed",
        "overall_outcome": overall_outcome,
        "summary": "Static package preflight completed; agent behavior was not evaluated.",
    }


def _check_bullets(checks: list[dict[str, Any]], integrity_by_path: dict[str, dict[str, Any]]) -> list[str]:
    """Short Spanish summary of the hygiene checks for the live pipeline."""
    intact = sum(1 for result in integrity_by_path.values() if result["outcome"] == "passed")
    outcomes = Counter(check["outcome"] for check in checks)
    credential_hits = sum(
        len(check.get("findings") or []) for check in checks if check["check_id"] == "credential_pattern_scan"
    )
    bullets = [
        f"{intact} de {len(integrity_by_path)} archivos íntegros (SHA-256 y tamaño)",
        f"{outcomes['passed']} verificaciones pasaron, {outcomes['failed']} fallaron",
        "Sin patrones de credenciales" if not credential_hits else f"{credential_hits} posible(s) credencial(es) expuesta(s)",
    ]
    if outcomes["not_assessed"]:
        bullets.append(f"{outcomes['not_assessed']} no se pudieron evaluar")
    return bullets


def _profile_bullets(profile: Mapping[str, Any]) -> list[str]:
    if not profile.get("artifact_path"):
        return ["Sin agent.yaml: el perfil queda vacío", "Los aspectos usan lo que declaran prompts y skills"]
    bullets = [f"Leído de {profile['artifact_path']}"]
    if profile.get("name"):
        bullets.append(f"{profile['name']} {profile.get('version') or ''}".strip())
    if profile.get("autonomy"):
        bullets.append(f"Autonomía: {profile['autonomy']}")
    if profile.get("tools_count") is not None:
        bullets.append(f"{profile['tools_count']} herramienta(s) declarada(s)")
    return bullets


def _quality_evidence(
    package: AgentPackage,
    storage_root: Path,
    integrity_by_path: dict[str, dict[str, Any]],
    checks: list[dict[str, Any]],
    manifest_document: Mapping[str, Any] | None,
) -> BundleEvidence:
    """Collect verified text for the quality engine; text never leaves this process."""
    texts: dict[str, str] = {}
    unread: list[str] = []
    agent_definitions: dict[str, dict[str, Any]] = {}
    budget = MAX_QUALITY_TOTAL_TEXT_BYTES
    for artifact in package.artifacts:
        if not _is_recognized_text_artifact(artifact):
            continue
        size = artifact.size_bytes or 0
        if (
            integrity_by_path.get(artifact.path, {}).get("outcome") != "passed"
            or size > MAX_QUALITY_TEXT_BYTES
            or size > budget
        ):
            unread.append(artifact.path)
            continue
        try:
            text = _read_verified_blob(
                artifact, storage_root, max_bytes=MAX_QUALITY_TEXT_BYTES
            ).decode("utf-8")
        except (OSError, RuntimeError, ValueError, UnicodeDecodeError):
            unread.append(artifact.path)
            continue
        budget -= size
        texts[artifact.path] = text
        if artifact.path.lower().endswith((".md", ".markdown")):
            frontmatter = _read_frontmatter(text)
            if frontmatter is not None:
                agent_definitions[artifact.path] = frontmatter

    manifests = [artifact for artifact in package.artifacts if _is_agent_manifest(artifact)]
    manifest = manifest_document
    manifest_path = manifests[0].path if len(manifests) == 1 else None
    if not manifests:
        status = "absent"
    elif len(manifests) > 1:
        status = "ambiguous"
    elif integrity_by_path[manifests[0].path]["outcome"] != "passed":
        status = "not_verified"
    else:
        status = "parsed" if manifest is not None else "invalid"
    return BundleEvidence(
        artifacts=package.artifacts,
        checks=checks,
        manifest=manifest,
        manifest_path=manifest_path,
        manifest_status=status,
        texts=texts,
        unread_text_paths=unread,
        agent_definitions=agent_definitions,
    )


def _read_frontmatter(text: str) -> dict[str, Any] | None:
    """Read the bounded YAML frontmatter used by Claude Code subagents and skills."""
    match = re.match(r"^---[ \t]*\r?\n(.{0,65536}?)\r?\n---[ \t]*(\r?\n|$)", text, re.DOTALL)
    if match is None:
        return None
    try:
        document = yaml.safe_load(match.group(1))
    except (yaml.YAMLError, RecursionError):
        return None
    if not isinstance(document, Mapping) or not _basic_yaml_tree_is_bounded(document):
        return None
    kept: dict[str, Any] = {}
    for key in FRONTMATTER_FIELDS:
        value = document.get(key)
        if isinstance(value, str) and len(value) <= 4000:
            kept[key] = value
        elif isinstance(value, list) and len(value) <= 200 and all(
            isinstance(item, str) and len(item) <= 256 for item in value
        ):
            kept[key] = value
    return kept if ("name" in kept or "description" in kept) else None


def _profile_package(
    package: AgentPackage,
    storage_root: Path,
    integrity_by_path: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]], Mapping[str, Any] | None]:
    """Prefer one verified uploaded manifest; otherwise use explicit catalog metadata."""
    recognized = [artifact for artifact in package.artifacts if _is_agent_manifest(artifact)]
    if not recognized:
        fields = _catalog_profile_fields(package)
        profile = _profile_payload(
            fields,
            source="catalog_metadata",
            status="assessed" if fields else "not_assessed",
            artifact_path=None,
        )
        return profile, [], None

    if len(recognized) > 1:
        references = [
            {"artifact_path": artifact.path, "sha256": artifact.sha256}
            for artifact in recognized
        ]
        profile = _profile_payload(
            {},
            source="ambiguous_uploaded_manifests",
            status="ambiguous",
            artifact_path=None,
            artifact_paths=[artifact.path for artifact in recognized],
        )
        return profile, [
            {
                "check_id": "agent_manifest_profile",
                "applicability": "applicable",
                "execution_status": "not_run",
                "outcome": "not_assessed",
                "evidence_mode": "unavailable",
                "evidence_refs": references,
                "summary": "Multiple recognized agent manifests are present; no manifest was selected.",
                "error": "Manifest selection is ambiguous.",
            }
        ], None

    artifact = recognized[0]
    integrity = integrity_by_path[artifact.path]
    reference = {"artifact_path": artifact.path, "sha256": artifact.sha256}
    if integrity["outcome"] != "passed":
        return (
            _profile_payload(
                {},
                source="uploaded_manifest",
                status="not_assessed",
                artifact_path=artifact.path,
            ),
            [
                _manifest_result(
                    artifact,
                    "not_assessed",
                    "Manifest was not inspected because artifact integrity did not pass.",
                    "Manifest integrity verification is required before parsing.",
                    reference,
                    evidence_mode="unavailable",
                    execution_status="not_run",
                )
            ],
            None,
        )

    document, error = _read_manifest_document(artifact, storage_root)
    fields = _extract_profile_fields(document) if document is not None else {}
    reference_declarations = _extract_manifest_references(document) if document is not None else []
    if error is not None:
        profile = _profile_payload(
            {},
            source="uploaded_manifest",
            status="failed",
            artifact_path=artifact.path,
        )
        return profile, [
            _manifest_result(
                artifact,
                "failed",
                "Uploaded agent manifest could not be safely profiled.",
                error,
                reference,
            )
        ], None

    catalog_fields = _catalog_profile_fields(package)
    conflicts = sorted(
        field
        for field in fields.keys() & catalog_fields.keys()
        if fields[field] != catalog_fields[field]
    )
    profile = _profile_payload(
        fields,
        source="uploaded_manifest",
        status="assessed",
        artifact_path=artifact.path,
        metadata_conflicts=conflicts,
    )
    results = [
        _manifest_result(
            artifact,
            "passed",
            "Verified uploaded manifest parsed; only documented profile fields were retained.",
            None,
            reference,
        )
    ]
    results.extend(
        _manifest_reference_results(
            artifact,
            reference,
            reference_declarations,
            package.artifacts,
        )
    )
    if conflicts:
        results.append(
            _manifest_result(
                artifact,
                "failed",
                "Uploaded manifest conflicts with catalog metadata for: " + ", ".join(conflicts) + ".",
                "Uploaded manifest values take precedence; conflicting catalog declarations remain visible.",
                reference,
                check_id="manifest_metadata_conflict",
            )
        )
    return profile, results, document


def _profile_payload(
    fields: dict[str, Any],
    *,
    source: str,
    status: str,
    artifact_path: str | None,
    artifact_paths: list[str] | None = None,
    metadata_conflicts: list[str] | None = None,
) -> dict[str, Any]:
    profile: dict[str, Any] = {
        **{field: fields.get(field) for field in PROFILE_FIELDS},
        "declared_fields": [field for field in PROFILE_FIELDS if field in fields],
        "source": source,
        "status": status,
        "artifact_path": artifact_path,
        "metadata_conflicts": metadata_conflicts or [],
    }
    if artifact_paths is not None:
        profile["artifact_paths"] = artifact_paths
    return profile


def _catalog_profile_fields(package: AgentPackage) -> dict[str, Any]:
    """Read only known fields explicitly present in catalog JSON metadata."""
    sources = [
        dict(package.manifest.model_extra or {}) if package.manifest else {},
        dict(package.model_extra or {}),
    ]
    fields: dict[str, Any] = {}
    for source in sources:
        for field, value in _extract_profile_fields(source).items():
            fields.setdefault(field, value)
    return fields


def _extract_profile_fields(document: Mapping[str, Any]) -> dict[str, Any]:
    metadata = document.get("metadata")
    metadata = metadata if isinstance(metadata, Mapping) else {}
    spec = document.get("spec")
    spec = spec if isinstance(spec, Mapping) else {}
    result: dict[str, Any] = {}
    for field in PROFILE_FIELDS:
        if field in {"name", "version", "team"}:
            value = metadata.get(field, document.get(field))
        elif field in {"purpose", "framework", "autonomy"}:
            value = spec.get(field, document.get(field))
        else:
            value = spec.get(field, document.get(field))
        normalized = _normalize_profile_value(field, value)
        if normalized is not None:
            result[field] = normalized
    return result


def _normalize_profile_value(field: str, value: Any) -> Any | None:
    if field in STRING_PROFILE_FIELDS:
        if field == "version" and isinstance(value, (int, float)) and not isinstance(value, bool):
            value = str(value)
        return value if isinstance(value, str) and value.strip() and len(value) <= 512 else None
    if field == "capabilities":
        if not isinstance(value, list) or len(value) > 100:
            return None
        if all(
            isinstance(item, str) and item.strip() and len(item) <= 256
            for item in value
        ):
            return value
        return None
    if field == "tools_count":
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
    return None


def _is_agent_manifest(artifact: ArtifactMetadata) -> bool:
    """Recognize only explicit manifest kinds and the documented filename conventions."""
    if artifact.kind.strip().lower() == "agent_manifest":
        return True
    parts = artifact.path.split("/")
    basename = parts[-1].lower()
    return basename.endswith(".agent.yaml") or (
        len(parts) == 1 and basename in {"agent.yaml", "agent.yml"}
    )


def _read_manifest_document(
    artifact: ArtifactMetadata, storage_root: Path
) -> tuple[Mapping[str, Any] | None, str | None]:
    """Parse one verified manifest as a bounded basic YAML tree, or explain why not."""
    if artifact.size_bytes is None or artifact.size_bytes > MAX_MANIFEST_BYTES:
        return None, "Manifest exceeds the 1 MiB size limit."
    try:
        content = _read_verified_blob(
            artifact, storage_root, max_bytes=MAX_MANIFEST_BYTES
        )
        document = yaml.safe_load(content.decode("utf-8"))
    except UnicodeDecodeError:
        return None, "Manifest is not valid UTF-8."
    except (yaml.YAMLError, RecursionError):
        return None, "Manifest YAML could not be parsed safely."
    except (OSError, RuntimeError, ValueError):
        return None, "Verified manifest bytes could not be safely read."

    if not isinstance(document, Mapping):
        return None, "Manifest root must be a mapping."
    if not _basic_yaml_tree_is_bounded(document):
        return None, "Manifest structure exceeds supported safety limits."
    return document, None


def _extract_manifest_references(document: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Retain only bounded declarations from the three supported manifest fields."""
    spec = document.get("spec")
    if "spec" not in document:
        spec = {}
    if not isinstance(spec, Mapping):
        return [
            {
                "family": family,
                "state": "not_assessed",
                "reason": "Manifest spec is not a mapping; declared references were not assessed.",
            }
            for family in ("prompts.system", "knowledge[*].path", "tools[*].spec")
        ]

    declarations: list[dict[str, Any]] = []

    def add(family: str, state: str, reason: str, raw_path: Any = None) -> None:
        if len(declarations) >= MAX_MANIFEST_REFERENCE_RESULTS:
            return
        declaration: dict[str, Any] = {
            "family": family,
            "state": state,
            "reason": reason,
        }
        if raw_path is not None:
            declaration["raw_path"] = raw_path
        declarations.append(declaration)

    prompts = spec.get("prompts")
    if "prompts" not in spec:
        add("prompts.system", "inapplicable", "No prompts.system path was declared.")
    elif not isinstance(prompts, Mapping):
        add("prompts.system", "not_assessed", "Manifest prompts structure is not a mapping.")
    elif "system" not in prompts:
        add("prompts.system", "inapplicable", "No prompts.system path was declared.")
    elif isinstance(prompts["system"], str):
        add("prompts.system", "declared", "", prompts["system"])
    else:
        add("prompts.system", "not_assessed", "Manifest prompts.system is not a string path.")

    for field, family, reference_key in (
        ("knowledge", "knowledge[*].path", "path"),
        ("tools", "tools[*].spec", "spec"),
    ):
        if field not in spec:
            add(family, "inapplicable", f"No {field} references were declared.")
            continue
        entries = spec[field]
        if not isinstance(entries, list):
            add(family, "not_assessed", f"Manifest {field} structure is not a list.")
            continue
        if not entries:
            add(family, "inapplicable", f"No {field} references were declared.")
            continue
        for index, entry in enumerate(entries):
            if (
                len(declarations) >= MAX_MANIFEST_REFERENCE_RESULTS - 1
                and index < len(entries) - 1
            ):
                declarations.append({
                    "family": family,
                    "state": "not_assessed",
                    "reason": "Manifest reference count exceeds the supported result limit.",
                })
                return declarations
            if not isinstance(entry, Mapping):
                add(family, "not_assessed", f"Manifest {field} entry is not a mapping.")
            elif reference_key not in entry:
                add(family, "inapplicable", f"Manifest {field} entry declares no path reference.")
            elif isinstance(entry[reference_key], str):
                add(family, "declared", "", entry[reference_key])
            else:
                add(family, "not_assessed", f"Manifest {family} reference is not a string path.")

    return declarations


def _manifest_reference_results(
    manifest: ArtifactMetadata,
    manifest_reference: dict[str, Any],
    declarations: list[dict[str, Any]],
    artifacts: list[ArtifactMetadata],
) -> list[dict[str, Any]]:
    """Compare safe relative references to inventory metadata without opening paths."""
    inventory: dict[str, ArtifactMetadata] = {}
    for artifact in artifacts:
        try:
            canonical = canonical_archive_path(artifact.path)
        except IngestionError:
            continue
        if canonical == artifact.path:
            inventory[canonical] = artifact

    results: list[dict[str, Any]] = []
    for declaration in declarations:
        family = declaration["family"]
        state = declaration["state"]
        reference_path: str | None = None
        matched: ArtifactMetadata | None = None
        reason = declaration["reason"]
        if state == "declared":
            try:
                reference_path = canonical_archive_path(declaration["raw_path"])
            except (IngestionError, TypeError):
                state = "failed"
                reason = "Declared manifest reference is not a safe canonical relative path."
            else:
                matched = inventory.get(reference_path)
                if matched is None:
                    state = "failed"
                    reason = "Declared manifest reference is missing from the uploaded artifact inventory."
                else:
                    state = "passed"
                    reason = (
                        "Declared manifest reference exists in the uploaded artifact inventory; "
                        "referenced content and behavior were not validated."
                    )

        if state == "failed" and reference_path is None:
            # Unsafe raw values are intentionally never copied into persisted results.
            result_path = None
        else:
            result_path = reference_path
        evidence_refs = [manifest_reference]
        if matched is not None:
            evidence_refs.append({"artifact_path": matched.path, "sha256": matched.sha256})
        applicability = "inapplicable" if state == "inapplicable" else "applicable"
        outcome = "not_assessed" if state in {"not_assessed", "inapplicable"} else state
        results.append(
            {
                "artifact_path": manifest.path,
                "artifact_sha256": manifest.sha256,
                "check_id": "manifest_reference_inventory",
                "applicability": applicability,
                "execution_status": "not_run" if outcome == "not_assessed" else "completed",
                "outcome": outcome,
                "evidence_mode": "unavailable" if outcome == "not_assessed" else "supported",
                "evidence_refs": evidence_refs,
                "reference_family": family,
                "reference_path": result_path,
                "summary": reason,
            }
        )
    return results


def _basic_yaml_tree_is_bounded(root: Any) -> bool:
    """Accept only basic values in a bounded YAML graph without cycles."""
    active_containers: set[int] = set()
    container_heights: dict[int, int] = {}
    node_count = 0

    def visit(value: Any, depth: int) -> bool:
        nonlocal node_count
        if depth > MAX_MANIFEST_DEPTH:
            return False
        node_count += 1
        if node_count > MAX_MANIFEST_NODES:
            return False
        if isinstance(value, Mapping) or isinstance(value, list):
            identity = id(value)
            if identity in active_containers:
                return False
            if identity in container_heights:
                return depth + container_heights[identity] <= MAX_MANIFEST_DEPTH
            active_containers.add(identity)
            max_child_height = -1
            if isinstance(value, Mapping):
                for key, item in value.items():
                    if not isinstance(key, str) or not visit(key, depth + 1):
                        active_containers.remove(identity)
                        return False
                    if not visit(item, depth + 1):
                        active_containers.remove(identity)
                        return False
                    if isinstance(item, (Mapping, list)):
                        max_child_height = max(
                            max_child_height, container_heights[id(item)]
                        )
            else:
                for item in value:
                    if not visit(item, depth + 1):
                        active_containers.remove(identity)
                        return False
                    if isinstance(item, (Mapping, list)):
                        max_child_height = max(
                            max_child_height, container_heights[id(item)]
                        )
            height = max_child_height + 1 if max_child_height >= 0 else 0
            active_containers.remove(identity)
            container_heights[identity] = height
            return depth + height <= MAX_MANIFEST_DEPTH
        return (
            value is None
            or isinstance(value, (str, bool, int))
            or (isinstance(value, float) and math.isfinite(value))
        )

    return visit(root, 0)


def _manifest_result(
    artifact: ArtifactMetadata,
    outcome: str,
    summary: str,
    error: str | None,
    reference: dict[str, Any],
    *,
    check_id: str = "agent_manifest_profile",
    evidence_mode: str = "supported",
    execution_status: str = "completed",
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "artifact_path": artifact.path,
        "artifact_sha256": artifact.sha256,
        "check_id": check_id,
        "applicability": "applicable",
        "execution_status": execution_status,
        "outcome": outcome,
        "evidence_mode": evidence_mode,
        "evidence_refs": [reference],
        "summary": summary,
    }
    if error is not None:
        result["error"] = error
    return result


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
    if _is_agent_manifest(artifact):
        candidates.append(
            {
                "check_id": "agent_manifest_profile",
                "applicability": "applicable",
                "reason": "Artifact kind or exact filename convention identifies an agent manifest; only documented profile fields are read.",
            }
        )
    elif kind == "tool_schema":
        candidates.append(
            {
                "check_id": "tool_schema_json_object",
                "applicability": "applicable",
                "reason": "The declared artifact kind is tool_schema; only JSON syntax and object shape are checked.",
            }
        )
    elif _is_json_syntax_artifact(artifact):
        candidates.append(
            {
                "check_id": "json_syntax",
                "applicability": "applicable",
                "reason": "Artifact extension or media type identifies JSON; syntax is checked without interpreting values.",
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
    if _is_yaml_syntax_artifact(artifact):
        candidates.append(
            {
                "check_id": "yaml_syntax",
                "applicability": "applicable",
                "reason": "Artifact suffix or explicit YAML media type identifies configuration text; syntax is checked without interpreting values.",
            }
        )
    if _is_recognized_text_artifact(artifact):
        credential_applicability = "applicable"
        credential_reason = (
            f"Recognized text artifact; scan uses credential pattern catalogue "
            f"{CREDENTIAL_PATTERN_CATALOG_VERSION}, capped at 1 MiB."
        )
    else:
        credential_applicability = "inapplicable"
        credential_reason = "Artifact type is not recognized as text; credential patterns were not assessed."
    candidates.append(
        {
            "check_id": "credential_pattern_scan",
            "applicability": credential_applicability,
            "reason": credential_reason,
        }
    )
    return candidates


def _is_json_syntax_artifact(artifact: ArtifactMetadata) -> bool:
    media_type = (artifact.media_type or "").split(";", 1)[0].strip().lower()
    return Path(artifact.path).suffix.lower() == ".json" or media_type == "application/json"


def _is_yaml_syntax_artifact(artifact: ArtifactMetadata) -> bool:
    if _is_agent_manifest(artifact) or artifact.kind.strip().lower() == "tool_schema":
        return False
    media_type = (artifact.media_type or "").split(";", 1)[0].strip().lower()
    return (
        Path(artifact.path).suffix.lower() in {".yaml", ".yml"}
        or media_type in YAML_SYNTAX_MEDIA_TYPES
    )


def _is_recognized_text_artifact(artifact: ArtifactMetadata) -> bool:
    kind = artifact.kind.strip().lower()
    media_type = (artifact.media_type or "").split(";", 1)[0].strip().lower()
    basename = artifact.path.rsplit("/", 1)[-1].lower()
    suffix = Path(basename).suffix
    return (
        kind in TEXT_ARTIFACT_KINDS
        or media_type.startswith("text/")
        or media_type in TEXT_ARTIFACT_MEDIA_TYPES
        or suffix in TEXT_ARTIFACT_EXTENSIONS
        or basename == ".env"
        or basename.startswith(".env.")
        or basename in TEXT_ARTIFACT_BASENAMES
    )


def _check_credential_patterns(
    artifact: ArtifactMetadata, storage_root: Path, reference: dict[str, Any]
) -> dict[str, Any]:
    if artifact.size_bytes is None or artifact.size_bytes > MAX_CREDENTIAL_SCAN_BYTES:
        return _not_assessed(
            artifact,
            "credential_pattern_scan",
            "Recognized text artifact exceeds the 1 MiB scan limit; patterns were not assessed.",
            reference,
        )
    try:
        content = _read_verified_blob(
            artifact, storage_root, max_bytes=MAX_CREDENTIAL_SCAN_BYTES
        )
    except (OSError, RuntimeError, ValueError):
        return _not_assessed(
            artifact,
            "credential_pattern_scan",
            "Verified artifact bytes could not be safely read; patterns were not assessed.",
            reference,
        )
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return _not_assessed(
            artifact,
            "credential_pattern_scan",
            "Artifact is not valid UTF-8 text; patterns were not assessed.",
            reference,
        )
    if any(
        (ord(character) < 32 and character not in "\t\n\r\f")
        or 127 <= ord(character) <= 159
        for character in text
    ):
        return _not_assessed(
            artifact,
            "credential_pattern_scan",
            "Artifact contains binary or control data; patterns were not assessed.",
            reference,
        )

    findings: list[dict[str, Any]] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        for detector_id, pattern in CREDENTIAL_PATTERNS:
            if pattern.search(line):
                findings.append(
                    {"detector_id": detector_id, "line_number": line_number}
                )
    if findings:
        result = _check_result(
            artifact,
            "credential_pattern_scan",
            "failed",
            "supported",
            "Unverified credential-pattern match detected; this does not confirm an active credential.",
            reference,
        )
        result["pattern_catalog_version"] = CREDENTIAL_PATTERN_CATALOG_VERSION
        result["findings"] = findings
        return result
    result = _check_result(
        artifact,
        "credential_pattern_scan",
        "passed",
        "supported",
        "No listed credential patterns matched; this scan is not exhaustive.",
        reference,
    )
    result["pattern_catalog_version"] = CREDENTIAL_PATTERN_CATALOG_VERSION
    return result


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


def _check_json_syntax(
    artifact: ArtifactMetadata, storage_root: Path, reference: dict[str, Any]
) -> dict[str, Any]:
    if artifact.size_bytes is None or artifact.size_bytes > MAX_JSON_SYNTAX_BYTES:
        return _not_assessed(
            artifact,
            "json_syntax",
            "Recognized JSON artifact exceeds the 1 MiB syntax-check limit; syntax was not assessed.",
            reference,
        )
    try:
        content = _read_verified_blob(
            artifact, storage_root, max_bytes=MAX_JSON_SYNTAX_BYTES
        )
    except (OSError, RuntimeError, ValueError):
        return _not_assessed(
            artifact,
            "json_syntax",
            "Verified JSON bytes could not be safely read; syntax was not assessed.",
            reference,
        )
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return _not_assessed(
            artifact,
            "json_syntax",
            "Recognized JSON artifact is not valid UTF-8; syntax was not assessed.",
            reference,
        )

    try:
        json.loads(text, parse_constant=_reject_non_json_constant)
    except (ValueError, RecursionError):
        return _check_result(
            artifact,
            "json_syntax",
            "failed",
            "supported",
            "Recognized JSON artifact has invalid JSON syntax.",
            reference,
            error="JSON syntax validation failed.",
        )
    return _check_result(
        artifact,
        "json_syntax",
        "passed",
        "supported",
        "Recognized JSON artifact has valid syntax; parsed values were discarded.",
        reference,
    )


def _check_yaml_syntax(
    artifact: ArtifactMetadata, storage_root: Path, reference: dict[str, Any]
) -> dict[str, Any]:
    if artifact.size_bytes is None or artifact.size_bytes > MAX_YAML_SYNTAX_BYTES:
        return _not_assessed(
            artifact,
            "yaml_syntax",
            "Recognized YAML artifact exceeds the 1 MiB syntax-check limit; syntax was not assessed.",
            reference,
        )
    try:
        content = _read_verified_blob(
            artifact, storage_root, max_bytes=MAX_YAML_SYNTAX_BYTES
        )
    except (OSError, RuntimeError, ValueError):
        return _not_assessed(
            artifact,
            "yaml_syntax",
            "Verified YAML bytes could not be safely read; syntax was not assessed.",
            reference,
        )
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return _not_assessed(
            artifact,
            "yaml_syntax",
            "Recognized YAML artifact is not valid UTF-8; syntax was not assessed.",
            reference,
        )

    try:
        document = yaml.safe_load(text)
    except (yaml.YAMLError, RecursionError):
        return _check_result(
            artifact,
            "yaml_syntax",
            "failed",
            "supported",
            "Recognized YAML artifact has invalid or unsupported syntax.",
            reference,
            error="YAML syntax validation failed.",
        )

    bounded = _basic_yaml_tree_is_bounded(document)
    del document
    if not bounded:
        return _not_assessed(
            artifact,
            "yaml_syntax",
            "Recognized YAML artifact exceeds supported structure limits; syntax was not assessed.",
            reference,
        )
    return _check_result(
        artifact,
        "yaml_syntax",
        "passed",
        "supported",
        "Recognized YAML artifact has valid syntax; parsed values were discarded.",
        reference,
    )


def _reject_non_json_constant(value: str) -> None:
    raise ValueError("Invalid JSON constant.")


def _read_verified_blob(
    artifact: ArtifactMetadata, storage_root: Path, *, max_bytes: int | None = None
) -> bytes:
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
    if max_bytes is not None and (
        artifact.size_bytes is None or artifact.size_bytes > max_bytes
    ):
        raise ValueError("Blob exceeds the supported read limit")
    with resolved.open("rb") as stored_file:
        content = stored_file.read(max_bytes + 1) if max_bytes is not None else stored_file.read()
    if max_bytes is not None and len(content) > max_bytes:
        raise ValueError("Blob exceeds the supported read limit")
    if len(content) != artifact.size_bytes or hashlib.sha256(content).hexdigest() != artifact.sha256:
        raise ValueError("Blob changed after integrity verification")
    return content


def _not_assessed(
    artifact: ArtifactMetadata,
    check_id: str,
    reason: str,
    reference: dict[str, Any],
    *,
    applicability: str = "applicable",
) -> dict[str, Any]:
    return _check_result(
        artifact,
        check_id,
        "not_assessed",
        "unavailable",
        reason,
        reference,
        applicability=(
            "inapplicable"
            if check_id == "content_format_not_assessed"
            else applicability
        ),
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
