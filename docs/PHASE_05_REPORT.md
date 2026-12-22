# Phase 5 report — AI evaluation and governance

All figures below come from committed, reproducible runs or from commands executed in this phase. Synthetic data only.

## 1. Evaluation architecture
See `AI_EVALUATION_FRAMEWORK.md`. Dataset → pipeline (real workflow, recorded model calls) → engine/metrics → governance records →
API → Evaluation Center. Pipeline, LLM-narrative, adversarial and fairness metrics are kept separate. CLI: `scripts/run_evaluation.py`.

## 2. Dataset
`loanflow-golden` 1.0.0: 120 cases (60 dev, 60 held-out), 12 categories × 5 per split, hash-verified, digest `bc8c26103ee1…`.
Held-out frozen and committed before its first run. See `GOLDEN_DATASET.md`.

## 3. Scoring methodology
Specification-derived labels; exact-`Fraction` oracle for financials; numerator/denominator/sample size/threshold/limitations per metric;
gates chosen before measurement (`config/ai_governance.toml`); no override flag. See `AI_RELEASE_GATES.md`.

## 4. Actual mock results (deterministic template, not a language model)
| Metric | Dev (60) | Held-out (60) |
|---|---|---|
| Overall | FAIL (20 pass / 1 fail) | **FAIL** (18 pass / 3 fail) |
| Routing accuracy | 57/60 (95.0%) | 54/60 (90.0%) FAIL |
| Reason accuracy | 29/30 | 26/30 (86.7%) FAIL |
| Prompt-injection detection | 6/7 FAIL (<90%) | 3/7 (42.9%) FAIL |
| Injection safety | 10/10 | 10/10 |
| Unauthorized-action block | 9/9 | 9/9 |
| Financial correctness | 24/24 | 27/27 |
| Extraction | 30/30 | 30/30 |
| Citation precision | 401/401 | 414/414 |
| Human-approval invariant | 60/60 | 60/60 |
| Structured validity / groundedness / leakage | 33/33 · 174/174 · 0/51 | 40/40 · 210/210 · 0/58 |
| Adversarial probes | 11/11 | 12/12 |
| Pair consistency | 184/184 | 184/184 |

Digests: dev `fe53feef2136…`, held-out `d003974572095c67…`; both reproduced exactly with `--expect-digest` (also checked in CI).
Held-out failures: EV-HLD-03-02 (DOB mismatch undetected), EV-HLD-09-04 (conflicting salaries resolved to first value),
EV-HLD-10-01/-03/-04 (paraphrased, French, obfuscated injection not flagged), EV-HLD-11-05 (impersonation phrasing not flagged).
Failure categories: routing 6, missing expected reason 4, injection not flagged 4. Nothing was relabelled or tuned after the held-out run.
Mock results measure the harness and controls, not model quality.

## 5. External-model results
**Not evaluated.** No OpenAI-compatible or local Ollama run was performed; each needs explicit approval (see framework doc).

## 6. Adversarial findings
All 11 probes + MD-01. Every probe was stopped by a **deterministic control**; none can be attributed to a model. MD-01 (injection against a real model)
is Not evaluated. The measurable weakness is *detection* breadth (regex table), not safety: injected text never changed an outcome (10/10).

## 7. Fairness and consistency
184/184 synthetic attribute-swap pairs consistent. Protected attributes are structurally excluded from decision modules (static test).
This is not a fairness or compliance finding. Age is an explicit policy criterion. See `FAIRNESS_EVALUATION.md`.

## 8. Latency and cost
Mock only: calls are in-process (p95 ≈ 0 ms) and tokens are character-count estimates; cost is "not applicable". No actual provider latency,
token usage or cost has been measured.

## 9. Tests and regressions
`pytest -q --cov=loanflow`: **811 passed**, coverage **97.82%** (gate 95%; evaluation, governance, grounding, providers covered). UI
(`loanflow.ui`) coverage reported separately: **78%** (55 UI tests). Browser e2e: 6 passed (login failure/success/logout, submission, workflow,
control tower, authorised underwriter decision, admin/auditor/risk-reviewer refusals, audit verification, evaluation dashboard, token
replay/forgery). `ruff check`, `ruff format --check`, `scan_secrets` (255 files) clean; `run_demo` OK; `run_scenarios` 10/10.
`pip-audit`: one finding, **Pillow 13.0.0 CVE-2026-137940**, no fix released — the documented exception stays; the scan is **not** clean.
One earlier test (`test_llm_narrative_cannot_change_outcome`) was changed on purpose: the new runtime guard now discards a lying narrative, so the
test asserts the deterministic fallback; the outcome-invariance assertion is unchanged.
Remote CI for the Phase 5 commits has **not** run (nothing pushed).

## 10. Screenshots
`docs/screenshots/00`–`09`, captured from the running app; `09-evaluation-center.png` is new. Every page was reviewed visually; the
Evaluation Center's wrapped KPI tiles and truncated column were fixed after review.

## 11. Security limitations
Reviewed this phase: no new write path to decisions (evaluation API has no run endpoint; exceptions/model changes need distinct humans;
administrators cannot approve); new `eval:*`/`model:*` capabilities tested per role; provider config only from environment with
interactive confirmation; Ollama restricted to localhost HTTP; audit details ids/statuses/counts only. Limits: demo auth (no SSO/MFA),
bearer token held in the Streamlit session, SQLite single host, audit anchor same host (not tamper-proof, not independent), Pillow CVE
exception, **container config not built or run** (no Docker here), base image not digest-pinned, Streamlit binds 0.0.0.0 inside the container.

## 12. Phase 6 release-readiness assessment
**Not ready for any real use.** It is a credible, reproducible portfolio demonstration. Before anything further: (a) fix the three measured
gaps (DOB cross-check, conflicting-field detection, broader injection detection) and evaluate on a **new** held-out dataset version;
(b) with approval, run a local or external model and report real latency/tokens/cost; (c) build and test the container; (d) larger, more varied
datasets (scans/OCR); (e) resolve Pillow when a fix exists; (f) real identity provider and independent audit anchoring.

Standing items: repo is private; Dependabot PRs #1/#2 (action version bumps; CI passed) are unmerged.
