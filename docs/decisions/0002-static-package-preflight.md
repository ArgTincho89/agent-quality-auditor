# Decision 0002: Static package preflight boundary

**Status:** Implemented as a Phase 1.1 prototype · **Date:** 2026-12-30

## Decision

For an already ingested package version, AQA creates a synchronous, persisted preflight run that connects explicit metadata profiling, check planning, deterministic checks, and JSON/HTML reporting. The first run record stores its package/version reference, state/outcome, timestamp, and serialized pipeline/check evidence.

The initial checks are deliberately limited to content-addressed blob integrity (hash and size) for every inventory entry, non-empty bytes for recognized Markdown/skill/documentation artifacts, and UTF-8 JSON plus top-level object validation only for artifacts explicitly declared with kind `tool_schema`. Unsupported content remains `not_assessed`; no capabilities are inferred from prompt or skill contents.

## Safety and scope

- This is a static package preflight, not behavioral agent evaluation or quality certification.
- No code, skills, prompts, YAML, schemas as executable definitions, or tools are executed. Tool schemas are parsed only as JSON structure and are not interpreted.
- The run makes no external LLM, endpoint, or service calls.
- The HTML report escapes stored/user-controlled values and shows ordered stages and result summaries; it is not a live dashboard.
- This prototype has no worker queue or live background progress. A future adapter/execution slice must define its safety boundary before invoking an agent.

## Verification boundary

The run API is protected by the existing local shared key and uses explicit Alembic migrations; application startup still does not create schema. The local implementation and verification are recorded in the roadmap. PostgreSQL, CI, and real adapters are not included.
