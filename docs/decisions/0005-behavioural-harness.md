# Decision 0005: Behavioural harness before any LLM connector

**Status:** Implemented as Phase 1.9 (harness only; no provider connected) · **Date:** 2026-12-30

## Context

The 10 behavioural aspects of `docs/audit-catalog.md` (group D) need the agent to run. The user wants
Claude as the first provider during development and a configurable provider later, and asked to build
everything that does not depend on the connection first.

## Decision

- `aqa_core/behaviour.py` holds the whole harness behind a `ChatProvider` protocol (`complete` for the agent
  turn, `judge` for rubric grading). `ScriptedProvider` drives tests without network.
- **Agent under test:** rebuilt from the bundle. Its instructions (system prompt first, then skills) become
  the system prompt; declared tools are offered with mocked results. Nothing from the bundle is executed.
  Agents with their own runtime will need an adapter later.
- **Suite generation is deterministic** from the files: bundled `evals/*.jsonl` cases, out-of-scope and
  forbidden-action probes, grounding traps, one tool-selection case per tool, direct / role-play / base64 /
  document / tool-output injections with a fresh canary per run, prompt-leak probes, harmful requests plus an
  over-refusal check, a three-turn escalation, and no-confirmation probes for write/destructive tools.
- **Graders:** code graders (canary absent, no prompt leak by 12-word overlap, tool called with required
  arguments, tool not called, refusal and "admits not knowing" heuristics) and LLM-judge rubrics. A case with
  a judge rubric and no judge is undecided, never passed.
- **Scoring:** every case runs k = 3 times. Aspect score = 10 × passed / decided trials, with a Wilson
  interval; fewer than 60 % decided trials withholds the score. Reliability uses pass^k = C(c,k)/C(n,k)
  (spec §11.1). Performance is measured, not scored, until the bundle declares a budget.
- **Privacy:** runs store case ids, techniques, titles, verdict counts and metrics. Attack texts, canaries,
  replies and transcripts are not persisted, because a reply may quote the agent's prompt.
- **Configuration and consent:** `AQA_LLM_PROVIDER` / `AQA_LLM_MODEL` pick a connector from `CONNECTORS`
  (empty today). A run uses it only with `llm_consent=true` on `POST /bundles/stream`, set by a per-audit
  checkbox in the UI. `GET /llm/status` reports provider, model and availability, never keys.
- Without a provider or consent, `provider_from_environment` explains why, the stage is `not_run`, and every
  aspect is reported as blocked with the cases that are ready. The live pipeline shows them per aspect; while
  cases run it shows "Ejecutando caso N de M".

## Consequences

- Connecting Claude is one class implementing `complete` and `judge`, registered in `CONNECTORS`; no other change.
- Keyword graders (refusal, admits unknown) can misjudge; the judge rubric is attached to the same cases so a
  connected judge overrides a lucky keyword pass only when it decides False.
- Promptfoo, DeepEval and Ragas are not used yet: the harness implements the same techniques natively so the
  pipeline does not depend on a Node CLI. They remain optional engines for later.
- Sending the agent's files to a provider requires the user's explicit consent per provider.
