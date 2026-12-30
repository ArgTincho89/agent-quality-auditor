# Decision 0002: Static package preflight boundary

**Status:** Implemented as bounded Phase 1.1–1.2 slices · **Date:** 2026-12-30

## Decision

For an already ingested package version, AQA creates a synchronous, persisted preflight run that connects explicit metadata profiling, check planning, deterministic checks, and JSON/HTML reporting. The first run record stores its package/version reference, state/outcome, timestamp, and serialized pipeline/check evidence.

The initial checks are deliberately limited to content-addressed blob integrity (hash and size) for every inventory entry, non-empty bytes for recognized Markdown/skill/documentation artifacts, and UTF-8 JSON plus top-level object validation only for artifacts explicitly declared with kind `tool_schema`. Unsupported content remains `not_assessed`; no capabilities are inferred from prompt or skill contents.

## File-first profile extension (Phase 1.2)

The uploaded bundle is the primary input for static audits. Static profiling and file checks do not require an HTTP, Python, MCP, or other runtime adapter. AQA reads one manifest only when its artifact kind is `agent_manifest`, its basename ends with `.agent.yaml`, or its path is the root-level `agent.yaml` / `agent.yml`. Artifact integrity must pass before parsing. The parser is PyYAML `safe_load`, restricted to 1 MiB, one YAML document, a mapping root, and a bounded basic-value tree. Only `metadata.name/version/team` and `spec.purpose/framework/autonomy/domain/capabilities/tools_count` are retained.

An uploaded manifest takes precedence over catalog JSON metadata. A check result reports disagreements for known fields declared by both sources. Multiple recognized manifests produce an explicit ambiguous/not-assessed result rather than an arbitrary selection. If no recognized manifest exists, the profile uses explicit catalog metadata only. YAML text and unrecognized fields are excluded from persisted run results. Other YAML, Markdown, skills, code, and tool outputs are not parsed for profiling and remain unassessed unless a separate explicit check supports them.

Runtime adapters remain optional future work for behavior-specific tests, not a prerequisite for file-based audits. Any future invocation requires an explicit safe execution boundary, observable evidence, and a concrete test need.

## Safety and scope

- This is a static, file-based package preflight, not behavioral agent evaluation or quality certification.
- No code, skills, prompts, YAML, schemas as executable definitions, or tools are executed. Only the single explicitly recognized agent manifest may be parsed as data; tool schemas are parsed only as JSON structure and are not interpreted.
- The run makes no external LLM, endpoint, or service calls.
- The HTML report escapes stored/user-controlled values and shows ordered stages and result summaries; it is not a live dashboard.
- This prototype has no worker queue or live background progress. A future adapter/execution slice must define its safety boundary before invoking an agent.

## Verification boundary

The run API is protected by the existing local shared key and uses explicit Alembic migrations; application startup still does not create schema. Audit result JSON already supports the profile and check data, so Phase 1.2 required no schema migration. The local implementation and verification are recorded in the roadmap. PostgreSQL, CI, and runtime adapters are not included.
