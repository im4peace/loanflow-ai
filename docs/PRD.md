# Product Requirements — LoanFlow AI

## 1. Purpose
LoanFlow AI is an open-source portfolio platform showing how a multi-agent system can orchestrate
personal-loan origination while keeping credit decisions deterministic, human-authorised and auditable.
It is a **demonstration**: customers are synthetic, bank integrations are simulated, and policies are
illustrative, not regulatory guidance or a real bank's rules.

## 2. Context
- Market: UAE retail lending demo. Currency AED, timezone Asia/Dubai.
- Audience: engineers, architects and hiring managers evaluating agentic-AI design in regulated domains.

## 3. Personas
| Persona | Need |
|---|---|
| Loan Officer | Review a recommendation with evidence, then approve, decline or return for information. |
| Credit Risk Manager | Configure policy thresholds and see how they change outcomes. |
| Compliance / Audit Reviewer | Reconstruct who/what did what, when, under which policy version. |
| Platform Engineer | Run and test everything offline with a mock LLM. |
| Applicant (synthetic) | Submit an application and see its status. |

## 4. Goals
1. End-to-end simulated flow: intake → documents → KYC → credit → affordability → underwriting
   recommendation → human decision → simulated booking → audit.
2. Deterministic financial and policy logic, independent of any LLM.
3. Mandatory human authorisation before booking/disbursement.
4. Complete, tamper-evident audit trail of agent and human actions.
5. Reproducible tests and evaluation without paid APIs.

## 5. Non-goals
Real customer data, real bank/bureau/KYC connections, production deployment, regulatory certification,
autonomous credit approval, any claim of real-world model accuracy.

## 6. Functional scope (by phase)
| Phase | Scope |
|---|---|
| 1 | Domain models, calculations, policy engine, synthetic data, docs, CI — **done** |
| 2 | LLM abstraction (mock default), SQLite persistence, 11-state lifecycle, trusted human approval boundary, agent framework, onboarding / credit / affordability / underwriting / governance agents, LangGraph workflow with checkpoints, hash-chained audit — **done** (see PHASE_02_REPORT.md) |
| 3 | Simulated integration framework; identity/screening/bureau/income/core-banking adapters; Document Intelligence and KYC/Compliance agents; prompt-injection handling; parallel verification workflow; duplicate prevention; external audit checkpoints; dependency governance — **done** (see PHASE_03_REPORT.md) |
| 4 | FastAPI service, real reviewer authentication, simulated loan booking gated on human approval |
| 5 | Streamlit UI (officer console, audit viewer) |
| 6 | AI evaluation harness, fairness review, external audit anchoring, Docker, release hardening |

## 7. Business rules (illustrative, configurable)
Debt burden ratio ≤ 50% (inclusive); minimum income, age, credit score; maximum age at maturity;
missed-payment tiers (decline vs. refer); income-multiple referral. See `config/policy.default.toml`.
Hard-rule failure means *ineligible under policy*; referral rules route to human review.
Nothing here constitutes an approval.

## 7a. Phase 2 behavioural requirements (implemented)
- A case can never be approved, rejected or returned from review except by an authenticated human through the approval service.
- A recommendation and its approval are bound to the exact data reviewed; changes make them stale.
- Missing information routes to a manual-action state; agent failure routes to `FAILED`; both are audited.
- Interrupted runs resume from persisted checkpoints without repeating completed work.

## 7b. Phase 3 behavioural requirements (implemented)
- Unresolved or failed identity, screening, bureau or income checks are never treated as success; they route to a person or to a resumable safe-failure state.
- A confirmed simulated screening block stops the case at `POLICY_INELIGIBLE`; a potential match returns it for human review. No recommendation is produced for either.
- Income that is unverified or mismatched is not used; the deterministic finance engine only sees employer-verified income.
- Document text is untrusted data: it can be flagged but can never change policy, authority, workflow or outcomes. No document text is sent to a model.
- Re-submitting the same loan request returns the original application and is audited.
- The audit log can be checked against signed checkpoints held outside the database (truncation and consistent rewrites are detected).
- Booking and disbursement remain unimplemented; only a disabled interface exists.

## 8. Non-functional requirements
- Determinism: same input + policy version ⇒ same result.
- Traceability: every agent run and decision recorded with timestamp (Asia/Dubai) and actor.
- Offline reproducibility; no secrets in repo; minimal dependencies.
- Testability: ≥ boundary and invalid-input coverage on all calculations and rules.

## 9. Success criteria (measurable, no invented numbers)
- All tests pass in CI on every push, with a branch-coverage gate of 95%.
- No code path approves a case without a human `ApprovalDecision` (tested now); no code path books a loan at all until Phase 4.
- Every application's lifecycle can be reconstructed from the audit log alone.
- Evaluation results are published only from committed, reproducible runs.

## 10. Risks
| Risk | Mitigation |
|---|---|
| Reader mistakes demo for real credit advice | Disclaimers in README, UI and outputs |
| LLM hallucination affects a decision | LLMs never compute money or decide; recommendations only |
| Bias in policy or models | Governance doc; evaluation and fairness checks planned in Phase 6 |
| Scope creep | Phase gates with explicit approval |
