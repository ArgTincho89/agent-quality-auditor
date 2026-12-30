# Decision 0004: Static quality scoring from file contents

**Status:** Implemented as Phase 1.8 · **Date:** 2026-12-30

## Context

The preflight (Phases 1.1–1.6) only checked package hygiene: integrity, syntax, references and credential
patterns. A real upload (a Markdown subagent with a README) produced six passing checks and "no findings",
which users read as "the audit did nothing". The product goal is a 0–10 score per quality aspect with a
justification and recommendations. Earlier slices deliberately avoided inferring anything from prompt
contents.

## Decision

- Add `aqa_core/quality.py`: a pure function `score_quality(BundleEvidence)` that reads the integrity-verified
  recognised text files (≤ 1 MiB each, 16 MiB total) and the parsed manifest, and scores the 16 static
  aspects of `docs/audit-catalog.md` (groups definition, control, engineering). The 10 behavioural aspects are
  listed as `requires_execution` and never scored.
- This reverses the earlier "no inference from prompt contents" boundary, on purpose. Content is read in
  memory only; results carry paths, line numbers, counts and our own Spanish text, never file content or
  matched values (tested for prompts, e-mails and card numbers).
- Honesty rules: unknown criteria do not count; more than 40 % unknown weight withholds the score
  ("insufficient evidence"); not-applicable aspects are excluded; keyword heuristics are confidence `baja`
  and earn at most 85 % of their weight.
- Risk tier R1–R4 follows functional spec §7.2 with min/max tiers when factors are unknown. Static blockers:
  credential match, failed integrity, autonomous destructive tool without approval.
- Markdown agent definitions with YAML frontmatter (e.g. Claude Code subagents) are recognised: name,
  description, tools and model feed identity, least privilege and risk.
- No LLM, network call or execution. Method id `static-rules`, version `1.0`, stored with every run.

## Consequences

- Every upload now gets scores, even a single Markdown file.
- Keyword rules give false positives and negatives; the report says so and labels their confidence. An
  optional LLM review (slice 1.9, explicit consent, credentials masked) is the planned way to raise confidence.
- Scores from `static-rules` 1.0 are not comparable with later method versions; the version is persisted.
- The functional verdict (Certificado/Condicional/Rechazado, spec §11.5) still requires behavioural runs.
