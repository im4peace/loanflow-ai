# AI Governance — LoanFlow AI

Scope: this demo. It is not a certified compliance framework. Statements below describe design intent
and what the code enforces today; unimplemented controls are marked *(planned)*.

## 1. Human authority
- Agents emit `UnderwritingRecommendation` (advisory). The model forces `requires_human_decision=True`.
- `ApprovalDecision` requires a named human (`decided_by_type=human`); agent/system identifiers are rejected.
  *Enforced in models today.*
- Booking/disbursement requires an approved decision *(enforced in Phase 4)*.

## 2. Deterministic controls
LLMs never calculate money, evaluate policy or set thresholds. Calculations and rules are pure Python
with Decimal, boundary tests and invalid-input rejection.

## 3. Transparency and explainability
Each policy finding carries rule id, actual value, limit and severity. Recommendations must include a
non-empty rationale. The policy version is recorded with each evaluation.

## 4. Auditability
`AgentExecution` records agent, times, provider, summaries and errors. `AuditEvent` is append-only and
SHA-256 hash-chained (`prev_hash` → `event_hash`). Tamper-evident only; no external anchoring. *(Persistence in Phase 2.)*

## 5. Data protection
Synthetic data only; `SYN-` references; fictional names. No real PII in prompts, logs or fixtures.
Secrets only via environment; `.env` is git-ignored; `.env.example` holds empty placeholders.

## 6. Fairness and bias
Phase 1 policy uses no protected attributes in rules, but nationality and age exist on the applicant
(age is used for eligibility limits, as in many lending policies). A fairness review of rules and any
model-assisted steps is *planned* (Phase 6). No fairness claims are made now.

## 7. LLM risk controls
| Risk | Control |
|---|---|
| Hallucinated facts | LLM output is narrative; numbers come from deterministic code *(Phase 3)* |
| Prompt injection via documents | Document text treated as untrusted data; no tool authority *(Phase 3)* |
| Provider outage / cost | Mock provider default; tests run offline |
| Model drift | Pinned provider config; regression evaluation *(Phase 6)* |

## 8. Evaluation honesty
No accuracy or performance figures are published unless produced by a committed, reproducible script.
Synthetic-data results do not predict real-world performance.

## 9. Incident and change control
Policy changes are versioned (`policy_version`) and reviewed via pull request; decisions reference the
version they were made under.

## 10. Limitations
Illustrative policy, simulated integrations, tamper-evident (not immutable) logging, no authentication yet.
