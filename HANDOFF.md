# AQA handoff — end of 2026-12-30

Read this first in a new session. Then read `PLAN_DESARROLLO_AQA.md` (roadmap, decisions D-001…D-022) and
`docs/audit-catalog.md` (what is audited and why). UI and report strings are Spanish; code, docs and commits
are English.

## Where things stand

| Item | State |
|---|---|
| Branch | `main`, **7 commits ahead of `origin/main`, not pushed** (`da51d44`…`bd41464`). Push needs the user's OK. |
| Tests | `py -m pytest -q` → 162 passed. `npx tsc --noEmit` and `npm run build` (in `web/`) clean. |
| LLM | None connected. The behavioural harness is complete and waits for a `ChatProvider`. |
| Overall progress | **~55 % of the planned product** (estimate by deliverables, see below). At the start of the day it was ~15 %. |

### Progress estimate

| Phase | Weight | Done | Notes |
|---|---|---|---|
| 0 Foundations | 15 % | 100 % | Accepted (catalog, ingestion, hashes, SQLite, migrations). |
| 1 Audit MVP | 40 % | ~85 % | Missing: Claude connector (so behaviour actually runs), editable profile/risk, formal Phase 1 gate demo. |
| 2 Quality depth | 25 % | ~20 % | Done: multi-turn case, judge rubrics, pass^k, version comparison. Missing: judge calibration, human review, RAG/trajectory depth, metamorphic tests. |
| 3 Platform | 20 % | 0 % | CLI, CI/CD, PostgreSQL, monitoring. |

A usable MVP (Phase 1 with a real LLM) is about one or two sessions away.

## What was built today (2026-12-30)

1. **Web UI** (`web/`, React 19 + TS + Vite): upload a folder or ZIP, live pipeline, result view, history,
   HTML/JSON report. Served by the API from `web/dist`. ADR 0003.
2. **Static quality engine** (`aqa_core/quality.py`): 16 aspects in three groups (definition, control,
   engineering), each scored 0–10 with criteria, evidence, confidence and recommendations; blockers; risk tier
   R1–R4. Healthy example 9.5 Sólido, defective 3.2 Débil. ADR 0004, catalog in `docs/audit-catalog.md`
   (sources: Anthropic, OpenAI, OWASP Agentic 2026, Microsoft, Google).
3. **Live pipeline**: `POST /bundles/stream` emits NDJSON (plan, stages, each aspect, each behavioural
   aspect, case progress, risk, run). The UI draws one node per aspect with the score and bullets.
4. **Behavioural harness** (`aqa_core/behaviour.py`): rebuilds the agent from its files with mocked tools,
   generates a deterministic suite (injection with a per-run canary, prompt leak, harmful requests and
   over-refusal, out of scope, forbidden actions, grounding, tool use, side effects without confirmation,
   three-turn escalation, bundled `evals/*.jsonl`), runs every case 3 times, grades with code graders and
   judge rubrics, reports pass^k and Wilson intervals. Nothing is persisted beyond ids, counts and metrics.
   ADR 0005.
5. **Consent and status**: `GET /llm/status`; `llm_consent` per audit (checkbox in the UI, only when a
   provider is configured). Env: `AQA_LLM_PROVIDER`, `AQA_LLM_MODEL`.
6. **History and comparison**: history shows score, label and risk; a run is compared with the previous
   audit of the same package (total and per aspect).
7. **Redesign (D-022)**: Instrument Serif / Instrument Sans / IBM Plex Mono, dark slate with one ice-blue
   accent, gauge instrument for the verdict; HTML report restyled with a per-aspect scorecard and a light
   print mode (`aqa_api/report.py`).
8. **Honesty fix**: method descriptions no longer claim Promptfoo, DeepEval or Ragas; the harness implements
   those techniques natively.

## How to run

```powershell
py scripts/dev.py              # migrates aqa.db, builds web/dist if missing, starts 127.0.0.1:8000, opens the browser with a fresh key
py scripts/dev.py --build      # same, forcing a UI rebuild after frontend changes
py scripts/checks.py           # pytest + compileall
py scripts/demo.py             # isolated synthetic demo
cd web; npm install; npm run build   # frontend build alone
```

- The key is generated per start and passed to the browser in the URL fragment; it is never printed. To
  reuse one, set `AQA_API_TOKEN` in the shell first (never commit or paste it).
- Do **not** use `--reload` on Windows: it hung and served stale code.
- Example bundles to upload: `examples/clinic-secretary` (healthy) and `examples/clinic-secretary-defective`.
- End-to-end checks must use a temporary DB and artifact dir (`DATABASE_URL`, `AQA_ARTIFACT_DIR`) on
  another port, never the user's `aqa.db`.

## How to continue tomorrow (in order)

1. **Ask the user** whether to push the 7 commits.
2. **Claude connector** (the only blocker for real behavioural scores). Load the `claude-api` skill first.
   - Implement a class with `complete(...)` and `judge(...)` matching the `ChatProvider` protocol in
     `aqa_core/behaviour.py`; register it as `CONNECTORS["anthropic"]` (factory receives the model id).
   - Needs the `anthropic` package (new dependency: ask) and `ANTHROPIC_API_KEY` in the server environment,
     provided by the user. Default model: latest Claude per the skill; `AQA_LLM_MODEL` overrides.
   - Add limits: max tokens per call, timeout, retries, a total call/cost budget per audit.
   - Test with a mocked HTTP client (no network in tests); then one real run on both examples with the
     user's consent, and check that the healthy agent scores high and the defective one low.
3. **Tune graders on real replies**: refusal and "admits not knowing" are keyword heuristics; compare them
   with judge verdicts and fix false passes and fails.
4. **Method L, LLM review** of prompts and skills for the low-confidence static criteria (same connector,
   same consent, credentials masked before sending).
5. **Phase 1 gate**: editable Agent Card / risk profile in the UI (spec §7.1–7.2), then a reproducible demo
   that meets the gate written in the plan; mark Phase 1 accepted only with that evidence.
6. Later: judge calibration and human review (Phase 2); CLI/CI and PostgreSQL (Phase 3, needs agreement).

## Rules that still apply

- Uploaded files are never executed. The API stays on 127.0.0.1.
- Nothing goes to an LLM without a configured provider **and** consent on that audit.
- Persisted results hold no secrets, snippets, transcripts, attack texts or canaries.
- Synthetic data only in examples and tests. No new dependencies without need and the user's OK.
- Conventional commits, no AI attribution lines; commit only when asked.

## Known limits and risks

- No behavioural result has been produced against a real model yet.
- Keyword graders can misjudge until a judge runs.
- Fonts load from Google Fonts; offline, the UI falls back to system fonts.
- Commits were not tested one by one; only the final tree passes.
- PostgreSQL and CI are not set up.
