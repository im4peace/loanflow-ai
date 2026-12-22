# Model card: LoanFlow AI narrative component

| | |
|---|---|
| Component | Narrative summary writer (`agents/_narrative.py`), prompt `narrative` v1.0.0 |
| Intended use | Short, non-binding summary of trusted structured facts for a human reader (demo) |
| Not intended | Any decision, number, policy threshold, routing, extraction or authorization. Real customers. Production lending. |
| Default provider | `mock:mock-1` — a deterministic template, **not a language model** |
| Other providers | OpenAI-compatible and local Ollama: supported, gated, **not evaluated** |
| Inputs sent to a model | fixed system prompt + one line of trusted facts (ids, bands, counts, rounded figures). No names, income, document text |
| Output handling | Pydantic-validated; lexical grounding guard discards ungrounded text and falls back to a deterministic summary |
| Registry | only `mock:mock-1` approved; no external model approved |

## Measured (mock, held-out, dataset 1.0.0) — see `PHASE_05_REPORT.md`
Structured validity 40/40, groundedness 210/210, unsupported-claim 0/210, leakage 0/58. These describe the mock and the
harness. **External-model results: Not evaluated.**

## Grounding scorer calibration
48 hand-labelled texts: detects 19/24 ungrounded (79.2%), 0/24 false positives on grounded. Known misses are semantic
(e.g. "The loan is approved." when facts say `recommend_approve`; "excellent record"). It is lexical, not a fact-checker.

## Risks and mitigations
Fabricated numbers/claims → guard + deterministic fallback. Injection → untrusted text never reaches a model; narrative cannot
affect outcome (outcome-invariance tested). Provider failure/timeout → narrative is optional; workflow unaffected.
Residual: a real model's behaviour is unmeasured; semantic fabrications can pass the lexical guard.


## Phase 5.1 status
No language model has been evaluated unless the Evaluation Center shows an `ollama` run (the typed confirmation must be given by a human at a terminal). All figures in this repository are from the mock provider and measure the harness and deterministic controls. See PHASE_05_1_REMEDIATION.md.
