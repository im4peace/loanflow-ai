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
| 1 | Domain models, calculations, policy engine, synthetic data, docs, CI (**this phase**) |
| 2 | SQLite persistence, append-only audit log, mock LLM provider, agent base + execution tracing |
| 3 | LangGraph orchestration with the nine agents; simulated bureau/KYC/core-banking adapters |
| 4 | FastAPI service, human approval workflow, booking gate |
| 5 | Streamlit UI (officer console, audit viewer) |
| 6 | AI evaluation harness, responsible-AI reports, Docker, release hardening |

## 7. Business rules (illustrative, configurable)
Debt burden ratio ≤ 50% (inclusive); minimum income, age, credit score; maximum age at maturity;
missed-payment tiers (decline vs. refer); income-multiple referral. See `config/policy.default.toml`.
Hard-rule failure means *ineligible under policy*; referral rules route to human review.
Nothing here constitutes an approval.

## 8. Non-functional requirements
- Determinism: same input + policy version ⇒ same result.
- Traceability: every agent run and decision recorded with timestamp (Asia/Dubai) and actor.
- Offline reproducibility; no secrets in repo; minimal dependencies.
- Testability: ≥ boundary and invalid-input coverage on all calculations and rules.

## 9. Success criteria (measurable, no invented numbers)
- All unit tests pass in CI on every push.
- No code path books a loan without a human `ApprovalDecision` (tested from Phase 4).
- Every application's lifecycle can be reconstructed from the audit log alone.
- Evaluation results are published only from committed, reproducible runs.

## 10. Risks
| Risk | Mitigation |
|---|---|
| Reader mistakes demo for real credit advice | Disclaimers in README, UI and outputs |
| LLM hallucination affects a decision | LLMs never compute money or decide; recommendations only |
| Bias in policy or models | Governance doc; evaluation and fairness checks planned in Phase 6 |
| Scope creep | Phase gates with explicit approval |
