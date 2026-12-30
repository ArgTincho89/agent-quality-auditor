# Decision 0003: Product web UI and one-call file-first upload

**Status:** Implemented as Phase 1.7 · **Date:** 2026-12-30

## Context

The two-step API (register an inventory JSON, then upload a ZIP that must match it exactly) suits scripts but not a person dropping a folder in a browser. The roadmap made a polished product UI and the ZIP → profile → visible pipeline → results journey the immediate priority.

## Decision

| Area | Decision |
|---|---|
| Upload API | `POST /bundles?package_id=…&version=…` takes a raw `application/zip` body, derives the inventory from the ZIP directory, registers the version, ingests it with the existing `ingest_zip` safeguards and runs the static preflight. One transaction: any failure leaves no package row. The existing two-step routes are unchanged. |
| Inventory inference | `aqa_core.bundle_inventory.infer_artifact` classifies each path by naming convention only (root `agent.yaml`/`*.agent.yaml` → `agent_manifest`, `SKILL.md` → `skill`, `.md` under `prompts/`/`instructions/` → `prompt`, other `.md` → `documentation`, `.json` under `tools/` → `tool_schema`, JSON/YAML/TOML/INI → `configuration`, else `file`). No content is read for classification. |
| Run history | `GET /runs?limit=` lists recent runs with outcome counts. |
| Frontend | React 19 + TypeScript + Vite in `web/`, matching the functional spec's stack. Only extra runtime dependency: `fflate`, to zip a dropped folder or normalise a dropped ZIP in the browser (strip one shared top folder and OS junk such as `__MACOSX/`, so a root `agent.yaml` stays at the root). |
| Serving | `npm run dev` proxies the API on `127.0.0.1:8000`. When `web/dist` exists, FastAPI also serves it at `/`; API routes take precedence. |
| Access | The UI asks for the existing shared local key and keeps it in `sessionStorage` for that tab only. No new auth model. |
| Honesty in the UI | Results show four buckets: passed, failed, not assessed, not applicable. A skipped check is never drawn as passed. The scan animation runs only while the synchronous request is pending; it is not live per-check progress. |

## Consequences

- A user can audit a folder end to end without knowing the inventory format.
- Kind inference is heuristic. A `tools/*.json` file that is not a JSON object fails the tool-schema check; users who need other kinds can still use the two-step API.
- Check summaries produced by the backend remain in English; the UI adds Spanish explanations for failed checks and pipeline stages.
- `examples/` holds a healthy and a defective synthetic agent; `tests/test_bundle_upload.py` locks their expected results.

## Not included

Live progress, workers, editing the profile, risk classification, behavioural evaluation and production authentication.
