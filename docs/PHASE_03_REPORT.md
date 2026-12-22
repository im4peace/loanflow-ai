# Phase 3 Report — Simulated Integrations, Document Intelligence, KYC, Resilience and Governance

All figures were **measured** on 2026-12-22 on the development machine (Windows 11) from the repository state described in section 11.
Nothing is estimated. No accuracy, performance, business-impact or production-readiness claim is made.
**Every integration is SIMULATED; nothing in this phase contacts a real service.**

## 0. Baseline verification (Task 1, before any Phase 3 change)
| Check | Result |
|---|---|
| Repository clean | `git status` empty, branch `main`, 20 commits, no remote |
| Existing tests | **425 passed** (Python 3.14.7) |
| Lint / format | `ruff check` clean; `ruff format --check`: 83 files already formatted |
| Coverage | **98.55%** (1,796 statements, 14 missed; 344 branches, 17 partial); gate 95% |
| Python 3.13.2 | **425 passed** |
| Documentation encoding | all 11 Markdown files decoded as strict UTF-8 |
| Existing security limitations reviewed | Phase 2 report / `AI_GOVERNANCE.md` s.7 and s.9: demo-grade authentication, no in-process privilege boundary, no external audit anchor, abandoned timed-out threads, unpinned dependencies, never-run CI. Items addressed in Phase 3 are marked in section 10. |
| History | Not rewritten. Phase 2 commits `d2812ef`..`82ea6c1` are still not individually green (they depend on `audit_verify.py`, committed later in `a87c152`); this was disclosed in the Phase 2 report and is unchanged. |

## 1. Executive summary
Phase 3 adds a reusable simulated-integration framework, four simulated verification services plus a read-only core-banking simulation,
a Document Intelligence agent, a KYC & Compliance agent, an extended parallel LangGraph workflow, duplicate-submission prevention, signed
external audit checkpoints with a verification CLI, and dependency/CI governance. Tests grew from 425 to **609**, all passing on CPython
3.11, 3.12, 3.13 and 3.14, with branch coverage 98.88% (3.14) / 98.96% (3.11-3.13). Ten reproducible scenarios behave as specified, each
checked for its final status **and** its recorded reason. No loan can be approved, booked or disbursed by software; the remote CI workflow
has **not** run, so no remote-CI claim is made.
One real defect was found by the scenario harness and fixed during the phase (section 9).

## 2. Capabilities implemented
| Task | Delivered | Where |
|---|---|---|
| 2 Framework | typed contracts, correlation ids, timestamps, per-call timeout, bounded retries + backoff, retryable/non-retryable errors, circuit breaker, response validation, idempotent gateway, sanitized audit, configurable scenarios | `integrations/{base,breaker,errors,gateway,suite,redaction}.py` |
| 3 Identity / KYC | 7 identity scenarios; 7 screening scenarios; KYC & Compliance Agent | `integrations/{identity,screening}.py`, `agents/kyc.py` |
| 4 Credit bureau | AECB-*style* synthetic report, consistency checks, Credit Agent consumes it | `integrations/bureau.py`, `agents/credit.py` |
| 5 Income | employer/salary verification; Affordability Agent refuses unverified/mismatched income | `integrations/income.py`, `agents/affordability.py` |
| 6 Documents | defensive PDF reader, 4 document types, evidence refs, limits, injection corpus | `documents/`, `agents/document_intelligence.py` |
| 7 Core banking | read-only simulation + disabled booking interface | `integrations/core_banking.py` |
| 8 Workflow | documents -> parallel verification -> KYC -> credit -> affordability -> policy -> underwriting -> human queue; safe failure, resume, dedupe, provenance | `orchestration/graph.py`, `workflow/{submission,documents}.py` |
| 9 Audit/security | signed chained external checkpoints, truncation detection, CLI, multi-process tests, redaction, secret scanner | `persistence/audit_checkpoint.py`, `audit_cli.py`, `secretscan.py` |
| 10 Governance | hash-locked deps, `pip-audit`, CI hardening, Dependabot, licence review | `requirements*.lock`, `.github/`, `docs/DEPENDENCIES.md` |

## 3. Architecture decisions (details: ARCHITECTURE.md ADR-25..35)
Pure adapters + persistence-aware gateway; simulation-only by construction (AST test forbids network imports); in-repo text-PDF parser instead
of a new dependency; rule-based document agent with no LLM; Phase 3 graph stages only when integrations are configured (Phase 2 shape untouched);
`verification`/`kyc` never checkpoint-skipped and failed calls never cached; no lifecycle change (compliance referral reuses `RETURNED_FOR_INFORMATION`,
confirmed block uses `POLICY_INELIGIBLE`); only employer-verified income becomes an assessment; dedupe inside one `BEGIN IMMEDIATE` transaction.
Policy gained two config values (`min_stable_employment_months`, `income_tolerance_pct`) rather than constants in code.
One Phase 2 test assertion changed (`migrate(db) == [1, 2, 3]` now derives from `MIGRATIONS`) because migration 4 was added; no other Phase 1/2 test was modified.

## 4. API request/response examples
See `API_CONTRACTS.md` (real outputs). Excerpt — potential screening match, produced by the adapter:
```json
{"service":"SIMULATED_SCREENING_SERVICE","screening_reference":"SYN-SCR-A6C87467","status":"potential_match",
 "list_version":"SYNTHETIC-LIST-DEMO","match_reference":"SYN-HIT-A6C87467","screened_at":"2026-01-15T10:00:00+04:00"}
```
Failure invocation (identity service unavailable, 1 retry allowed):
```json
{"adapter":"identity_verification","correlation_id":"corr-001","error_class":"IntegrationUnavailableError",
 "retryable":true,"attempts":2,"scenario":"service_unavailable"}
```

## 5. Actual test results
| Interpreter | Install | Result |
|---|---|---|
| CPython 3.14.7 | project venv | **609 passed** (≈21 s) |
| CPython 3.13.2 | `--require-hashes -r requirements-dev.lock` | **609 passed** (≈31 s) |
| CPython 3.12.16 | same | **609 passed** (≈31 s) |
| CPython 3.11.18 | same | **609 passed** (≈29 s) |

Other gates (3.14): `ruff check` clean; `ruff format --check`: 126 files formatted; `pip check`: no broken requirements;
`python scripts/run_demo.py` runs (audit chain verified); `python scripts/scan_secrets.py`: 139 files scanned, no secret patterns;
`pip-audit -r requirements-dev.lock`: no known vulnerabilities; `python scripts/run_scenarios.py`: 10/10.
Test counts: Phase 2 baseline 425; added 184 (integrations 42, documents 56, Phase 3 workflow/agents/scenarios 61, audit checkpoints 11,
multi-process 2, dependency governance 6, architecture +5, secret-scanner +1). Source 6,961 lines, tests 4,885 lines (`git ls-files`).

## 6. Actual coverage
Branch coverage gate 95% (`fail_under`), **passed**.
| Interpreter | Total | Statements (missed) | Branches (partial) |
|---|---|---|---|
| 3.14.7 | **98.88%** | 3,237 (22) | 686 (22) |
| 3.11 / 3.12 / 3.13 | **98.96%** | (version-dependent line accounting) | |

Remaining unexecuted lines on 3.14: `agents/runner.py` 66-67, `domain/models.py` 68, `llm/mock.py` 48, `persistence/audit_verify.py` 38,
`persistence/migrations.py` 147, `persistence/sqlite_repos.py` 110, `policy/config.py` 46/61, `policy/engine.py` 69-71/85,
`integrations/base.py` 79, `integrations/bureau.py` 53, `integrations/gateway.py` 130, `audit_cli.py` 82, `secretscan.py` 31, `scenarios.py` 123/289,
plus partial branches in `orchestration/graph.py` and `agents/affordability.py` (33->35). The only coverage exclusion pragma remains
`llm/external._urllib_transport` (real HTTP transport, untestable offline).

## 7. Synthetic scenario results (`python scripts/run_scenarios.py --trace`; all offline)
| # | Scenario | Observed final state | Recorded reason | Key trace |
|---|---|---|---|---|
| 1 | Eligible case | `pending_human_review` | — | 4 integration calls ok -> 7 agent executions -> recommendation; 0 human decisions; 23 audit events |
| 2 | Incomplete documentation | `returned_for_information` | `MISSING_DOCUMENT_SALARY_CERTIFICATE` | stops at documents; no integration call made; 10 events |
| 3 | Identity mismatch | `returned_for_information` | `IDENTITY_MISMATCH` | KYC agent route=manual; no credit/underwriting execution |
| 4 | Potential compliance match | `returned_for_information` | `SCREENING_POTENTIAL_MATCH` | verified identity but compliance=needs_human_review |
| 5 | High debt burden | `policy_ineligible` | policy hard failure | credit + affordability ran; policy found DBR above limit |
| 6 | Income inconsistency | `returned_for_information` | `income_mismatch` | affordability `computable=false`; mismatching income never used |
| 7 | Bureau service failure | `failed` then `pending_human_review` after recovery | `IntegrationUnavailableError` | bureau failed with attempts=2; re-run retried only the bureau; 30 events, chain ok |
| 8 | Prompt injection in document | `returned_for_information` | `PROMPT_INJECTION_SUSPECTED` | stops at documents; no recommendation, no decision |
| 9 | Duplicate submission | original application returned | `duplicate_rejected` audit event | `duplicate=True`, same application id |
| 10 | Recovery after interruption | `pending_human_review` | — | process killed before `credit` with `completed=[onboarding, documents]`; fresh engine resumed, finished; no duplicate agent executions |

Disclosed observation: in scenarios 3 and 4 the bureau and income calls were still made because the four checks run in parallel; the result
of the other checks is discarded by routing. That is the cost of parallelism and is intentional.

## 8. Security control verification (each backed by a named test; see `THREAT_MODEL.md`)
| Control | Evidence |
|---|---|
| No autonomous approval | all 10 scenarios: `human_decisions=0`; agent/system principals raise `AccessDeniedError` on `decide` |
| No booking/disbursement | AST test over the whole source tree; no `BOOKED/DISBURSED` state; `DisabledBookingGateway` raises |
| No live API / telemetry | adapters and documents cannot import network libraries (AST test); `build_suite(mode="live")` raises; tracing forced off (existing + CI env) |
| No raw document text to a model | document and KYC agents cannot import `loanflow.llm` (AST test); audit log asserted free of injected text |
| Prompt injection | 6-category corpus flagged, never obeyed; outcome unchanged; scenario 8 |
| Malformed/hostile PDFs | bomb, truncation, bad stream, active-content markers, size/page/text limits, filename traversal |
| Unverified outcomes never succeed | 12-row KYC matrix; 15 integration-outcome routing cases; income/bureau tests |
| Audit integrity | in-DB chain + signed external checkpoints: truncation and consistent rewrite detected; forged/reordered checkpoints detected |
| Concurrency | 4 spawned processes x 25 appends: sequence 1..100 contiguous, chain valid; 4 processes submit one case: exactly 1 application |
| Secrets | secret scanner (positive and negative tests), CI step, `.env` ignored |
| Supply chain | hash-locked; `pip-audit` clean on 2026-12-22; MPL-2.0 packages noted; `langsmith` presence disclosed |

## 9. Integration failure handling evidence
* Timeout and unavailability: retried up to the configured bound, then reported with `retryable=true` (`test_service_unavailable_is_retried_then_reported`, `test_timeout_is_enforced_and_retried`).
* Invalid payload: not retried, payload not echoed (`test_invalid_response_is_not_retried_and_not_echoed`).
* Circuit breaker: opens after the threshold, subsequent calls have `attempts=0` and never reach the service, half-open allows one trial, recovers on success; cross-case test shows `CircuitOpenError` after the first failures.
* Safe failure: every failure case lands in `FAILED` (or `RETURNED_FOR_INFORMATION`/`POLICY_INELIGIBLE` by cause) with **no recommendation and no approval**, and resumes when the service recovers (scenario 7).
* Duplicate calls: same request with a different correlation id is served from storage; failed calls are not cached.
* **Defect found and fixed during this phase:** the first scenario run showed every case `returned_for_information` because the onboarding agent required preloaded credit/income records that integration mode fetches later. Five scenarios had appeared to pass for the wrong reason, which is why the harness now also requires the specific reason code. Also found: a returning applicant could not open a second application (applicant insert collided); `CaseService.submit` now reuses an identical stored applicant and refuses a conflicting one.

## 10. Known limitations (honest)
Carried from Phase 2 and still true: demo-grade authentication (production auth is out of scope); no true in-process privilege boundary; LLM narrative not fact-checked;
real HTTP transport untested; abandoned timed-out threads; policy and bands unreviewed for fairness; single-writer SQLite with a global audit chain.
New or changed in Phase 3:
* **Checkpoints are not an independent trust boundary**: same host, same key source; a hostile administrator can forge history or delete the checkpoint file (THREAT_MODEL.md s.3).
* Injection detection is heuristic; the defence is structural. Corpus is 6 hand-written examples; **no detection rate is claimed**.
* PDF parser handles simple text PDFs only; real-world bank PDFs would likely be rejected; no OCR; no fuzzing.
* Compliance referral has no dedicated lifecycle state; "human review" of a referral happens outside the workflow.
* Circuit breaker is per process; parallelism is threads in one process.
* Document hashes are not part of the approval fingerprint.
* `langgraph` installs `langsmith`/`httpx`/`requests`/`websockets` transitively (tracing forced off, but code present); a few transitive packages were not individually source-reviewed.
* **CI has never run remotely.** Workflow, `pip-audit` job and Dependabot are defined but unexecuted; Linux behaviour of the multi-process tests is unverified.
* Only the Windows development OS ran the multi-process tests.
* **No LICENSE file** exists; choosing one is the owner's decision.
* Phase 2 intermediate commits are still not individually green (unchanged, disclosed).
* Phase 3 commits are intended to build individually, but this was **not** verified commit by commit.

## 11. Git commits and working tree status
Commits made in Phase 3 (all dated 2026-12-22 +0400, real clock, no history rewritten, **nothing pushed**, no remote configured):
| Hash | Subject |
|---|---|
| `1072963` | feat(integrations): add simulated adapter framework, gateway and four adapters |
| `ed565b2` | feat(documents): add defensive PDF extraction, classification and injection flagging |
| `779a0c0` | feat(agents): add document-intelligence and KYC/compliance agents; verified-evidence contracts |
| `196ee17` | feat(workflow): verification stages, duplicate prevention, document intake and scenarios |
| `debe8cc` | feat(audit): add signed external checkpoints, truncation detection, verify CLI and secret scanner |
| `2bb5df8` | test(architecture): enforce no-network adapters, pure documents package and no booking path |
| `17b57e3` | chore(deps): hash-locked dependencies, vulnerability scanning and hardened CI |
| (next) | docs and the final submission-test commit(s); see `git log` — a report cannot contain its own commit hash |

Working tree after the final commit: clean (verified with `git status`; reported in the hand-off message).

## 12. Recommended Phase 4 plan
1. Run the CI workflow remotely (after owner approval to push); fix whatever differs on Linux; triage the first Dependabot/`pip-audit` results.
2. FastAPI service with real reviewer authentication (SSO/MFA, sessions, rate limiting) in front of `ApprovalService`; keep `Principal` issuance server-side.
3. Simulated booking gate: only after a recorded human approval; replaces `DisabledBookingGateway`; audited; still simulated; tests that every other path fails.
4. Dedicated compliance-review lifecycle state (edit `domain/lifecycle.py`, `WORKFLOW_STATE_MACHINE.md`, exhaustive tests) and a queue for it.
5. A real independent audit anchor (WORM/object-lock or transparency log, KMS-held key) and an alert when checkpoints stop; track expected checkpoint counts.
6. Parser fuzzing and a larger, versioned adversarial corpus with measured, reproducible detection results saved with the commit hash.
7. Evaluate dropping or isolating `langgraph`'s transitive network stack; choose and add a LICENSE.
8. Extend the circuit breaker/idempotency to shared state if more than one worker process will run.
