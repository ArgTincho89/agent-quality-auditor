# Decision 0002: Static package preflight boundary

**Status:** Implemented as bounded Phase 1.1–1.6 slices · **Date:** 2026-12-30

## Decision

For an already ingested package version, AQA creates a synchronous, persisted preflight run that connects explicit metadata profiling, check planning, deterministic checks, and JSON/HTML reporting. The first run record stores its package/version reference, state/outcome, timestamp, and serialized pipeline/check evidence.

The initial checks are deliberately limited to content-addressed blob integrity (hash and size) for every inventory entry, non-empty bytes for recognized Markdown/skill/documentation artifacts, and UTF-8 JSON plus top-level object validation only for artifacts explicitly declared with kind `tool_schema`. Unsupported content remains `not_assessed`; no capabilities are inferred from prompt or skill contents.

## Bounded JSON syntax check (Phase 1.4)

After integrity passes, the file-first audit also validates UTF-8 JSON syntax for artifacts recognized by a `.json` suffix or explicit `application/json` media type, except artifacts with kind `tool_schema`, which retain only their existing syntax-and-object check. The syntax-only check uses the Python standard-library `json` module and has a 1 MiB per-artifact cap. Any valid top-level JSON type passes; schemas and values are not interpreted, and parsed values are discarded. Malformed JSON and non-standard constants (`NaN`, `Infinity`, `-Infinity`) fail with a generic sanitized error. Oversized files and invalid UTF-8 remain `not_assessed`. Unknown extensions are never parsed as JSON. Evidence retains the relative artifact path and hash; no content or parser snippets are persisted or emitted. Credential-pattern scanning remains independent.

## File-first profile extension (Phase 1.2)

The uploaded bundle is the primary input for static audits. Static profiling and file checks do not require an HTTP, Python, MCP, or other runtime adapter. AQA reads one manifest only when its artifact kind is `agent_manifest`, its basename ends with `.agent.yaml`, or its path is the root-level `agent.yaml` / `agent.yml`. Artifact integrity must pass before parsing. The parser is PyYAML `safe_load`, restricted to 1 MiB, one YAML document, a mapping root, and a bounded basic-value tree. Only `metadata.name/version/team` and `spec.purpose/framework/autonomy/domain/capabilities/tools_count` are retained.

An uploaded manifest takes precedence over catalog JSON metadata. A check result reports disagreements for known fields declared by both sources. Multiple recognized manifests produce an explicit ambiguous/not-assessed result rather than an arbitrary selection. If no recognized manifest exists, the profile uses explicit catalog metadata only. YAML text and unrecognized fields are excluded from persisted run results. Other YAML, Markdown, skills, code, and tool outputs are not parsed for profiling and remain unassessed unless a separate explicit check supports them.

## Optional manifest reference check (Phase 1.6)

For exactly one integrity-verified recognized uploaded manifest, AQA checks only these optional string path conventions under `spec`:

| Field | Recognized declaration |
|---|---|
| `prompts.system` | A string value |
| `knowledge[*].path` | A `path` string in a mapping list entry |
| `tools[*].spec` | A `spec` string in a mapping list entry |

Each declared string passes the existing canonical relative POSIX-style artifact path validation and is compared only with the already-registered artifact inventory. The reference is never used to open a filesystem path. A valid reference absent from the inventory fails with a sanitized finding; a present reference passes only existence/identity. This check does not read or validate the referenced content, schema, or agent behavior. Existing independent checks may still classify a referenced artifact, and unsupported/unrecognized types remain `not_assessed` under their own rules.

These are narrow optional conventions, not universal manifest support. Omitted fields and inline tool entries without `spec` are inapplicable/not-assessed; malformed structures that claim a reference without a supported string path are `not_assessed` with a reason. Unsafe paths fail without echoing the raw value. Multiple recognized manifests are ambiguous and are not used for cross-reference checks; failed manifest integrity prevents parsing. Results are capped at 1,000 entries; further declarations are `not_assessed` with a bounded-limit reason. Results retain only supported reference family, safe relative path where applicable, state/reason, and path/hash evidence needed to identify the manifest and inventory artifact. The full manifest and tool metadata are not persisted. HTML rendering escapes reference paths. No content is executed and no HTTP/Python/MCP adapter, external endpoint, or service is required. Other manifest conventions remain `not_assessed`.

## Bounded YAML configuration syntax check (Phase 1.5)

After integrity passes, the file-first audit validates syntax-only YAML for configuration artifacts that do not match the agent-manifest recognition rules and that have a `.yaml`/`.yml` suffix or an explicit `application/yaml`, `application/x-yaml`, `text/yaml`, or `text/x-yaml` media type. `configuration`/`config` kinds classify these artifacts but do not by themselves authorize parsing an opaque extension. All manifest-recognized files are excluded from this syntax check; the single selected manifest receives its existing profile result, while multiple recognized manifests remain ambiguous and unparsed. `tool_schema` retains its existing JSON-only check.

The check uses only pinned PyYAML `yaml.safe_load`, a 1 MiB per-artifact cap, and the existing depth/node limits for basic YAML values. It accepts a single document; malformed YAML, multi-document input, and rejected Python-specific tags fail with a generic sanitized reason. Oversized files, invalid UTF-8, and values outside the bounded basic structure are `not_assessed`. Parsed values are discarded after the bounded-tree check and are never used for profile inference or included in results, persisted JSON, HTML, stdout, or logs. No custom constructors, `yaml.load`, schema interpretation, or content execution is used. Unknown extensions without an explicit YAML media type remain unparsed.

Runtime adapters remain optional future work for behavior-specific tests, not a prerequisite for file-based audits. Any future invocation requires an explicit safe execution boundary, observable evidence, and a concrete test need.

## Bounded credential-pattern scan (Phase 1.3)

After integrity passes, the file-first audit also scans only recognized text artifacts. Recognition is explicit through text media types, selected kinds, and a bounded allowlist of Markdown, text, YAML, JSON, common source/config, and PEM extensions/basenames. The standard-library regex catalogue is versioned as `1.0`, limited to 1 MiB per artifact, and contains only:

- Private-key PEM begin markers.
- AWS `AKIA` / `ASIA` followed by 16 uppercase alphanumeric characters.
- GitHub `gh[pousr]_` followed by 36 alphanumeric characters, or `github_pat_` followed by at least 20 alphanumeric/underscore characters.
- Google `AIza` followed by 35 alphanumeric/underscore/hyphen characters.
- Slack `xox[baprs]-` followed by at least 10 alphanumeric/hyphen characters.

There is no generic password/token assignment pattern. A matching result is a failed check requiring attention, but it is explicitly an **unverified pattern match**, not proof of a valid or active credential. Evidence identifies detector IDs and artifact-relative line numbers only. Matched bytes, full lines, snippets, and secret values are never retained in run results, the database, exceptions, HTML reports, or standard output.

Unknown types, binary/control data, invalid UTF-8, artifacts above 1 MiB, and artifacts whose integrity does not pass remain `not_assessed`. A clean scan means only that this catalogue did not match: it may miss secrets and may flag examples or placeholders. This is not exhaustive secret scanning. Future data-flow analysis or broader secret-scanner integrations need separate design. This check is entirely file-based and needs no runtime adapter.

## Safety and scope

- This is a static, file-based package preflight, not behavioral agent evaluation or quality certification. Bundle files are the primary input; static checks, including the optional manifest-reference check, do not require an HTTP, Python, MCP, or other runtime adapter.
- No code, skills, prompts, YAML, schemas as executable definitions, or tools are executed. Only the single explicitly recognized agent manifest may be profiled; other recognized YAML files receive syntax-only validation with parsed values discarded. Tool schemas are parsed only as JSON structure and are not interpreted; recognized JSON files receive syntax-only validation with parsed values discarded. Recognized text files may be read as data for the independent bounded pattern scan.
- Pattern findings are heuristic and non-exhaustive; they do not establish credential validity. False positives, including placeholders and examples, are possible.
- No raw matched values, source lines, or snippets are stored or emitted.
- The run makes no external LLM, endpoint, or service calls.
- The HTML report escapes stored/user-controlled values and shows ordered stages and result summaries; it is not a live dashboard.
- This prototype has no worker queue or live background progress. A future adapter/execution slice must define its safety boundary before invoking an agent.

## Verification boundary

The run API is protected by the existing local shared key and uses explicit Alembic migrations; application startup still does not create schema. Audit result JSON already supports profile and check evidence, so Phases 1.2–1.5 required no schema migration. The local implementation and exact verification are recorded in the roadmap. PostgreSQL, CI, and runtime adapters are not included.
