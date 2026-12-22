# Backlog — LoanFlow AI

Status legend: ✅ done (Phase 1) · ⬜ planned. Acceptance criteria use Given/When/Then shorthand.

## Epic 1 — Domain & Deterministic Core (Phase 1) ✅
- **US-1.1** As an engineer, I want typed domain models so data is validated at boundaries.
  *AC:* invalid amounts, naive datetimes, unknown fields are rejected; models are immutable.
- **US-1.2** As a loan officer, I want exact repayment figures.
  *AC:* Decimal 2 dp; schedule closes at 0.00; total = sum of schedule; float/NaN/≤0 inputs rejected.
- **US-1.3** As a risk manager, I want configurable policy rules.
  *AC:* thresholds from TOML; boundaries inclusive and tested; findings include actual/limit; version recorded.
- **US-1.4** As a tester, I want reproducible synthetic cases.
  *AC:* same seed ⇒ same data; all references `SYN-`; cases run through policy.

## Epic 2 — Persistence, Audit & LLM Abstraction (Phase 2) ⬜
- **US-2.1** Store applications and executions in SQLite. *AC:* repositories round-trip models; migrations scripted.
- **US-2.2** Append-only audit log. *AC:* chain verifies; tampering a row is detected; no update/delete API.
- **US-2.3** LLM provider interface with mock. *AC:* deterministic mock; no network in tests; keys from env only.
- **US-2.4** Agent base class with tracing. *AC:* every run writes AgentExecution + AuditEvent, including failures.

## Epic 3 — Agent Orchestration (Phase 3) ⬜
- **US-3.1** LangGraph workflow across nine agents. *AC:* step order enforced; failed step halts safely.
- **US-3.2** Simulated bureau/KYC/document adapters. *AC:* clearly labelled simulated; fixtures synthetic.
- **US-3.3** Underwriting recommendation with rationale. *AC:* outcome derives from policy findings; LLM text cannot change outcome.
- **US-3.4** KYC & compliance screening. *AC:* failed KYC blocks progression to recommendation.

## Epic 4 — API & Human Approval (Phase 4) ⬜
- **US-4.1** FastAPI endpoints for submit/status/recommendation. *AC:* schema validation; error model.
- **US-4.2** Human decision endpoint. *AC:* requires named reviewer; agent identities rejected; reason mandatory.
- **US-4.3** Booking gate. *AC:* booking without approved decision returns an error and is audited.
- **US-4.4** Authentication for reviewers (demo-grade). *AC:* unauthenticated decision attempts rejected.

## Epic 5 — User Interface (Phase 5) ⬜
- **US-5.1** Officer console. *AC:* shows recommendation, findings, DBR, schedule; approve/decline/return.
- **US-5.2** Audit viewer. *AC:* filter by application; chain-integrity indicator.
- **US-5.3** Policy sandbox. *AC:* adjust thresholds on synthetic cases and see outcome shifts.

## Epic 6 — Evaluation & Responsible AI (Phase 6) ⬜
- **US-6.1** Evaluation harness with golden cases. *AC:* reproducible script; results saved with commit hash.
- **US-6.2** Fairness/consistency checks. *AC:* documented method; no unmeasured claims.
- **US-6.3** Prompt-injection test set for documents. *AC:* injected instructions never alter outcomes.
- **US-6.4** Docker packaging and release. *AC:* `docker run` serves API + UI offline with mock LLM.

## Epic 7 — Platform Quality (continuous)
- **US-7.1** CI lint + tests on push ✅. *AC:* workflow runs ruff and pytest.
- **US-7.2** Secret scanning and dependency audit ⬜. *AC:* CI fails on detected secrets.
- **US-7.3** Coverage gate ⬜. *AC:* threshold set from measured baseline.
