# AI Governance — LoanFlow AI

Scope: this demonstration. It is not a certified compliance framework or legal advice. "Enforced" means enforced in code **and** covered by a test.
"Planned" means not implemented.

## 1. Human authority (enforced)
| Control | Mechanism | Test |
|---|---|---|
| Agents cannot approve, reject or return a case | decision transitions require an HMAC-verified human principal and are reachable only through `ApprovalService` | `test_agent_cannot_approve`, `test_decision_transitions_refused_outside_approval_service` |
| Identities cannot be forged by string | `Principal` human tokens bound to a per-process secret; role is part of the signed message | `test_agent_impersonating_human_with_forged_identity_fails` (no token, wrong token, agent-name id, replayed token with elevated role) |
| Only authorised roles decide | `loan_officer`, `credit_manager`; `auditor` is read-only | `test_authenticated_but_unauthorized_role_cannot_decide` |
| Recommendations are advisory | `requires_human_decision: Literal[True]`; workflow stops at `PENDING_HUMAN_REVIEW` | `test_workflow_never_approves_across_150_synthetic_cases` |
| Approval is informed and current | binds recommendation id + version + material fingerprint; stale/superseded rejected | stale-approval tests |
| Policy cannot be bypassed | `POLICY_INELIGIBLE` has no route to review/approval; approval re-checks the stored policy result | `test_policy_ineligible_cannot_bypass_policy`, `test_policy_ineligible_cannot_be_approved` |
| Overrides are visible | approving against a non-approve recommendation sets `override_of_recommendation` in the audit event | `test_override_of_non_approve...` |
| No booking or disbursement | no such state or code exists in Phase 2 | state-machine tests |

## 2. Deterministic controls (enforced)
LLMs never calculate money, evaluate policy, or choose an outcome. The finance and policy packages cannot import any LLM or agent code (architecture test), and
the finance module contains no float arithmetic (AST test).

## 3. LLM risk controls
| Risk | Control | Status |
|---|---|---|
| Hallucinated advice affecting a decision | model output limited to a validated 600-char summary appended as a labelled "unverified" line; outcome computed in code | enforced |
| **Hallucinated or inconsistent narrative text** | none beyond labelling; the text is not fact-checked against the inputs | **known gap** |
| Malformed output | Pydantic validation, bounded retries, deterministic fallback | enforced |
| Prompt injection via documents | Phase 2 sends no document text; `wrap_untrusted` provided for Phase 3; injection test set planned | partial / planned |
| Data leakage to a provider | external calls need two explicit settings; only non-identifying structured facts are sent; https enforced; LangSmith tracing off by default | enforced |
| Secrets in logs | key never in `repr`/errors/records; `redact_secrets` on stored error text; secret-pattern scan test | enforced (pattern-based; not exhaustive) |
| Provider outage or cost | mock default; retries capped by `LOANFLOW_LLM_MAX_RETRIES`; failure never blocks the workflow | enforced |
| Model drift / quality | no evaluation yet; **no accuracy figures are claimed** | planned (Phase 6) |

## 4. Auditability
Every agent run, policy evaluation, recommendation, state change, human decision, material change and denied attempt is a hash-chained event;
see [AUDIT_AND_TRACEABILITY](AUDIT_AND_TRACEABILITY.md). Tamper-evident only; truncation and full rewrites need an external checkpoint that Phase 2 does not provide.

## 5. Data protection
Synthetic data only; `SYN-` references; execution records and audit details are data-minimised (ids and counts). The database is **not encrypted**
and the SQLite file is only as protected as the host. Do not load real data.

## 6. Fairness and bias
Rules use income, credit score, missed payments, age limits and policy thresholds. Age and nationality exist on the applicant; age is used only for
eligibility bounds, nationality is not used in any rule. No fairness testing has been performed. Policy thresholds are illustrative and
unvalidated. A bias review and disparate-impact checks are planned (Phase 6). **No fairness claim is made.**

## 7. Security posture (demo grade)
- Authentication is an in-process credential check (PBKDF2-HMAC-SHA256, 50k iterations, constant-time compare). There is no session management, MFA, rate limiting or lockout. Phase 4 must put a real authentication layer in front.
- The identity secret is per process; principals do not survive a restart.
- Python has no true privilege boundary: code running in the same process can call internal methods. The controls above defend against
  agents and mistakes inside the designed paths, not against malicious code in the process.
- SQLite file access bypasses all application controls.

## 7a. Phase 3 controls
- **Verification is evidence, not authority.** KYC/compliance, bureau and income results feed deterministic routing; none can approve. `verified` requires identity verified AND screening clear.
- **Unresolved is not success.** Timeouts, unavailability, invalid payloads and open circuits take a resumable safe-failure path; definitive negatives return the case to a person.
- **Untrusted documents.** The Document Intelligence Agent uses no LLM, so raw text cannot reach a model; injection phrases are flagged and escalated; text cannot change policy, roles or workflow.
- **Data minimisation.** Integration audit events carry ids, statuses and allow-listed fields only; request payloads are not stored; `redact()` scrubs logs.
- **Provenance.** Each agent execution lists `integration:<adapter>:<call_id>` evidence refs.
- **No booking.** Only a disabled `BookingGateway` interface exists; a source-tree test forbids a working implementation.

## 8. Change control
Policy values live in `config/policy.default.toml` with a `policy_version` recorded on every evaluation and recommendation. Changes go through pull request and tests.

## 9. Limitations
Illustrative policy; synthetic data; single-process SQLite; mock LLM by default and the real network transport untested; tamper-evident (not tamper-proof) log;
no authentication service; no fairness or accuracy evaluation; the audit checkpoint store is a simulated anchor on the same machine (not an independent trust boundary); heuristic injection detection can be bypassed;
the PDF parser handles only simple text PDFs; the circuit breaker is per process.
