[Español](README.md) | **English**

# Agent Quality Auditor

## Current foundation

The API exposes an unauthenticated `GET /health` and shared-key-protected catalog, ingestion, and static preflight run endpoints. Phase 1.2 adds bounded profiling from one explicitly recognized agent manifest, Phase 1.3 adds a bounded credential-pattern scan for recognized text files, Phase 1.4 adds syntax-only validation for recognized JSON artifacts, Phase 1.5 adds syntax-only validation for recognized non-manifest YAML configuration artifacts, and Phase 1.6 checks narrowly declared manifest file references against the uploaded inventory. Bundle files are the primary input for static audits; no HTTP, Python, or MCP runtime adapter is needed for these checks. This remains a file-based preflight, not behavioral agent evaluation. Phase 1.7 adds the product web UI in `web/` and a one-call `POST /bundles` upload that derives the inventory from the ZIP; Swagger/OpenAPI remains API documentation, not the product UI. See [PLAN_DESARROLLO_AQA.md](PLAN_DESARROLLO_AQA.md) for phase status and limits.

Requires Python 3.12 or newer. `requirements.txt` pins the direct project dependencies; it is not a complete transitive lock file.

## Install

```powershell
py -m pip install -r requirements.txt
```

## Run the API

```powershell
py -m uvicorn aqa_api.main:app --reload
```

The health endpoint is available at `http://127.0.0.1:8000/health`.

Catalog, ingestion, and audit-run requests require an `X-AQA-API-Key` header matching `AQA_API_TOKEN`. Configure the token through a secure local environment mechanism outside the repository; never commit, log, or paste its value into project files. If the server token is unset, protected endpoints return `503`; missing or invalid request keys return `401`.

This is a provisional shared local development key, not user identity, tenant isolation, RBAC, or production authentication. Keep the service bound to localhost and do not expose it over a network.

## Web UI (Phase 1.7)

Drop an agent folder or ZIP, see its profile, the pipeline and every check result. The UI is Spanish, as the functional spec requires.

```powershell
cd web
npm install
npm run dev      # http://127.0.0.1:5173, proxies the API on 127.0.0.1:8000
npm run build    # writes web/dist; FastAPI then also serves the UI at http://127.0.0.1:8000/
```

The UI asks once for the `AQA_API_TOKEN` value and keeps it only in that browser tab (`sessionStorage`). Try it with the synthetic agents in [`examples/`](examples/README.md): `clinic-secretary` has no failed checks, `clinic-secretary-defective` fails three.

Behavioural tests (`aqa_core/behaviour.py`) are generated for every audit: injection with a per-run canary, prompt-leak probes, harmful and over-refusal requests, out-of-scope and forbidden actions, grounding traps, tool selection with simulated tools, write-tool confirmation and a multi-turn escalation, each run 3 times (pass^k). They only run when `AQA_LLM_PROVIDER` names an implemented connector (none exists yet; Claude is planned first, `AQA_LLM_MODEL` optional) **and** the user ticks the consent box for that audit, because the agent's prompt and tools are sent to the provider. `GET /llm/status` reports the configuration without secrets. Otherwise the cases are reported as prepared but not run.

`POST /bundles?package_id=…&version=…` (raw `application/zip`, same API key) is what the UI calls: it derives the inventory from the ZIP paths by naming convention, registers, ingests and runs the static preflight in one transaction. `GET /runs?limit=` lists recent runs. See [Decision 0003](docs/decisions/0003-web-ui-and-file-first-upload.md).

## Database and migrations

`DATABASE_URL` selects the database. The default is the local SQLite file `sqlite:///./aqa.db`; PostgreSQL is the intended production database. Schema changes are applied explicitly, never at API import or startup:

```powershell
py -m alembic upgrade head
```

Use `py -m alembic downgrade -1` to revert the latest migration. Package metadata and SHA-256/size/storage-key references are persisted in SQLite-compatible SQLAlchemy tables; artifact bytes are stored locally outside the database. PostgreSQL is not verified.

## Safe artifact ingestion (provisional v1)

Register a package version and its complete artifact path inventory with `POST /packages` before uploading its bytes. Send the raw ZIP body (not multipart) to `POST /packages/{package_id}/versions/{version}/artifacts` with `Content-Type: application/zip` and the same `X-AQA-API-Key` header. The response includes each artifact's SHA-256, byte size, content-addressed storage key, and the package fingerprint. Repeating identical bytes is idempotent; different bytes for an already ingested version return `409`.

The transport choice is provisional: files may use arbitrary extensions and are retained as opaque bytes. The ZIP file list must exactly match the registered inventory. Ingestion does not parse, inspect, evaluate, import, or execute artifact contents.

| Limit | Default | Environment variable |
|---|---:|---|
| Compressed request body | 100 MiB | `AQA_MAX_COMPRESSED_BYTES` |
| One artifact | 50 MiB | `AQA_MAX_ARTIFACT_BYTES` |
| Total uncompressed package | 250 MiB | `AQA_MAX_PACKAGE_BYTES` |
| Artifact count | 1,000 | `AQA_MAX_ARTIFACT_COUNT` |
| Compression ratio | 1,000:1 | `AQA_MAX_COMPRESSION_RATIO` |

Limits must be positive integers within implementation ceilings. Blob files use `sha256/<first-two-hex>/<full-sha256>` keys under `AQA_ARTIFACT_DIR` (default `data/artifacts/`); archive paths are never used as filesystem paths. Keep any custom storage directory outside the repository or Git-ignored. The archive is streamed into a size-capped temporary file. Database writes happen only after blob storage succeeds. If the database transaction subsequently fails, unreferenced content-addressed blobs may remain as harmless orphans; no database row points to an unstored blob. Local databases, default artifact data, temporary files, environment files, and Python caches are ignored by Git.

## Static package preflight (Phase 1.1–1.6)

After a package version has been ingested, create a synchronous static preflight run:

```powershell
py -m alembic upgrade head
```

```http
POST /packages/{package_id}/versions/{version}/runs
GET  /runs/{run_id}
GET  /runs/{run_id}/report
```

All three routes require the same `X-AQA-API-Key` shared local key. Run JSON contains the ordered `profile` → `plan` → `deterministic_checks` → `report` stages, applicability reasons, per-artifact check results, and path/hash evidence references. The HTML endpoint renders the same persisted snapshot as a simple accessible report.

Checks verify each content-addressed blob's hash and size, check that recognized Markdown/skill/documentation artifacts are non-empty, and parse only artifacts explicitly declared with kind `tool_schema` as UTF-8 JSON with a top-level object. A separate syntax-only JSON check recognizes `.json` files and explicit `application/json` media types, excluding `tool_schema` so it receives no duplicate check. It runs only after integrity passes, uses a 1 MiB per-artifact cap, accepts any JSON top-level type, rejects non-standard constants, and discards parsed values. Oversized or invalid-UTF-8 JSON is `not_assessed`; malformed JSON fails with a generic error. A bounded YAML syntax check recognizes `.yaml`/`.yml` files and explicit `application/yaml`, `application/x-yaml`, `text/yaml`, or `text/x-yaml` media types; `configuration`/`config` kinds classify these artifacts but do not by themselves make opaque files parseable. It excludes the selected agent manifest and `tool_schema`, runs only after integrity passes, uses only PyYAML `yaml.safe_load`, and caps input at 1 MiB. Multi-document input, malformed YAML, and rejected Python-specific tags fail with a generic sanitized reason; oversized, invalid-UTF-8, or unsupported bounded structures are `not_assessed`. Parsed YAML values are discarded and never used for profile inference. A separate credential-pattern scan runs independently on recognized text artifacts after integrity passes. Unknown and unsupported content remains `not_assessed`, not passed.

For file-derived profiling, AQA recognizes only `kind == "agent_manifest"`, a basename ending in `.agent.yaml`, or a root-level `agent.yaml` / `agent.yml`. It verifies artifact integrity before reading the manifest and applies a 1 MiB cap, `yaml.safe_load`, single-document YAML parsing, a mapping-root requirement, and bounded structure checks. It extracts only `metadata.name/version/team` and `spec.purpose/framework/autonomy/domain/capabilities/tools_count`. The profile records the source, relative artifact path, status, and declared fields; unrecognized content and absent fields stay unknown. Multiple recognized manifests are reported as ambiguous and not parsed. Manifest-recognized files are excluded from the YAML syntax check; non-manifest YAML configuration files can receive syntax-only validation and cannot contribute profile fields.

One uploaded manifest takes precedence over catalog JSON metadata. A conflict result is emitted for any known field declared differently in both sources. When no recognized file manifest exists, profiling falls back only to explicit catalog metadata; it never infers a profile from Markdown or other artifacts.

### Optional manifest reference check (Phase 1.6)

For exactly one integrity-verified recognized uploaded manifest, AQA recognizes only these optional string paths under `spec`: `prompts.system`, each mapping's `knowledge[*].path`, and each mapping's `tools[*].spec`. Each declared path is validated with the existing canonical relative POSIX-style path rules and compared only with the already-registered artifact inventory; it is never used to open a filesystem path. A safe declared path absent from the inventory fails with a sanitized finding. A present path passes only the existence/identity check: this does not validate referenced content, schema, or agent behavior, and any separate content check retains its own recognition and `not_assessed` rules.

These are narrow optional conventions, not universal manifest support. Omitted fields and inline tool entries without `spec` are inapplicable; malformed claimed references are `not_assessed` with a reason; unsafe paths fail without echoing the raw value. Multiple recognized manifests remain ambiguous, and integrity failure prevents parsing. Results are capped at 1,000 entries; further declarations are `not_assessed` with a bounded-limit reason. Results retain only bounded relative reference paths, family/state/reason, and required manifest/inventory path-hash evidence—not the full manifest or tool metadata. No referenced file content is read by this check, no content is executed, and no HTTP/Python/MCP adapter or external service is required. Unsupported conventions remain `not_assessed`.

### Credential-pattern scan boundary

The scan uses the versioned standard-library regex catalogue `1.0` and a 1 MiB per-artifact byte cap. It applies only to recognized Markdown/skill/documentation, text, YAML, JSON, common source/config text, and PEM artifacts. The catalogue contains private-key PEM begin markers; AWS `AKIA`/`ASIA` plus 16 uppercase alphanumeric characters; GitHub `gh[pousr]_` plus 36 alphanumeric characters and `github_pat_` plus at least 20 alphanumeric/underscore characters; Google `AIza` plus 35 alphanumeric/underscore/hyphen characters; and Slack `xox[baprs]-` plus at least 10 alphanumeric/hyphen characters. It deliberately does not use a generic password/token assignment pattern.

A match fails the check as an **unverified pattern match**, not a confirmed active credential. Results retain only detector IDs and artifact-relative line numbers, in addition to the existing artifact path/hash evidence; matched bytes, source lines, and snippets are not stored or emitted. Unsupported types, binary/control data, invalid UTF-8, artifacts above the cap, and integrity failures are `not_assessed`. A clean result means only that the listed patterns did not match: this heuristic can miss secrets and can flag examples or placeholders. It is not exhaustive secret scanning. Malware and PII scanning are not implemented. Future data-flow analysis or broader secret scanners require separate design.

### JSON syntax check boundary

The syntax check recognizes only `.json` suffixes or explicit `application/json` media types; it never tries to parse arbitrary unknown extensions. Artifacts with kind `tool_schema` continue to use their existing syntax-and-object check only. After integrity passes, the syntax check decodes UTF-8 and validates JSON with the standard library, capped at 1 MiB per artifact. Any top-level JSON type is accepted because schemas and values are not interpreted. Parsed values are discarded and never included in results, persisted JSON, HTML, or stdout. Malformed JSON and non-standard constants such as `NaN` or `Infinity` fail with a generic sanitized error; oversized and invalid-UTF-8 files are `not_assessed`. The credential-pattern scan remains independent.

### YAML syntax check boundary

The syntax check recognizes only `.yaml`/`.yml` suffixes or explicit `application/yaml`, `application/x-yaml`, `text/yaml`, and `text/x-yaml` media types. `configuration`/`config` kinds describe YAML configuration artifacts but do not alone authorize parsing an opaque extension. Files matching the agent-manifest recognition rules are excluded from this check; `tool_schema` retains its existing JSON-only check. After integrity passes, PyYAML `yaml.safe_load` parses one UTF-8 YAML document with a 1 MiB cap; values must fit the existing bounded basic-tree limits. No custom constructors or `yaml.load` are used. Malformed, multi-document, or rejected Python-specific tags fail with a generic sanitized error. Oversized, invalid-UTF-8, and unsupported structures are `not_assessed`. Parsed values are discarded, never used to infer profile fields, and never included in results, persisted JSON, HTML, stdout, or logs. Other recognized non-manifest YAML configuration files receive syntax-only validation; no YAML content is executed.

No package code, skills, prompts, or tools are executed; no external LLM, endpoint, or service is called. Only one selected recognized agent manifest is profiled and checked for the three documented optional reference fields; multiple manifest candidates remain ambiguous and unparsed. Non-manifest YAML configuration files receive syntax-only validation and their parsed values are discarded. Tool schemas receive their existing structural JSON check; recognized JSON files receive syntax-only validation with parsed values discarded; credential-pattern scanning reads recognized text artifacts independently as data. A passed check is not a verdict on agent behavior or a quality certification. Static file audits do not need an execution adapter. An adapter is optional future work for behavior-specific tests and must have explicit safe execution boundaries before any invocation. Behavioral evaluation, live progress, a polished product UI, and the Phase 1 gate remain incomplete. Swagger/OpenAPI documents the API; it is not the intended user interface.

## Run local checks

Run the test suite and Python syntax compilation from the project root:

```powershell
py scripts/checks.py
```

The same script can be run with `python scripts/checks.py` where `py` is not available. Tests use HTTPX's in-process ASGI transport and do not require a running server. No CI workflow is configured; the provider-specific workflow remains undecided.

## Run the synthetic acceptance demo

From the project root, run:

```powershell
py scripts/demo.py
```

The demo explicitly migrates an isolated temporary SQLite database from `base` to `head`, then registers, uploads, and retrieves synthetic software-development and dental-clinic-secretary bundles through the API in-process. It also starts a static preflight and verifies that the report profile source is the uploaded `agent.yaml` file. It prints each package ID/version, artifact count, verified fingerprint, and success result; it never prints artifact contents or the ephemeral API token. A nonzero exit indicates a migration, API, artifact, profile-source, or hash verification failure.

The temporary database, blob directory, and high-entropy API token are isolated for the run; environment values are restored and temporary files are removed on success or failure. Work stays under the Git-ignored project `data/` directory. The demo binds no port, starts no external service, and does not access the default database or blob store. Artifacts remain opaque and are not evaluated or executed.

The demo covers the local foundation and bounded Phase 1 file-first slices; it does not mean AQA's audit product or Phase 1 is complete. Behavioral agent evaluation, execution adapters, live progress, and a full user-facing dashboard are not implemented. The limited credential-pattern check is heuristic and non-exhaustive; malware and PII scanning are not implemented. See the [Phase 0 decision report](docs/decisions/0001-phase-zero-foundation.md), [static preflight decision](docs/decisions/0002-static-package-preflight.md), and [roadmap](PLAN_DESARROLLO_AQA.md) for accepted decisions and limits.

Latest recorded local verification for Phase 1.6: `py scripts/checks.py` — 127 passed plus `compileall`; `py -m pip check` — `No broken requirements found.`; `py -m pytest -q tests/test_migrations.py` — 1 passed; `py scripts/demo.py` — two synthetic four-artifact bundles passed registration/upload/retrieval/preflight; whitespace and credential-pattern scans reported 0 findings in 36 non-ignored paths. Commits through Phase 1.6 are on `main` and pushed. PostgreSQL remains unverified and CI is not configured.

Next recommended step: an Agent Card with deterministic risk classification (functional spec §7) computed from the uploaded manifest and shown in the UI. Swagger is API documentation only. Do not prioritize or require a runtime adapter for static file audits; add further static checks only for a demonstrated package need. Behavioral evaluation and optional adapters come later, with explicit safe-execution boundaries. Keep the API bound to localhost; its shared key is provisional local development authentication, not production security.
