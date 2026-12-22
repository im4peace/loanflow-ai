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

## Epic 2 — Persistence, Audit & LLM Abstraction (Phase 2) ✅
- **US-2.1** Store applications and executions in SQLite. *AC (met):* repositories round-trip models; ordered, idempotent migrations; parameterised SQL.
- **US-2.2** Append-only audit log. *AC (met):* chain verifies; modification, removal and reordering detected; no update/delete API; DB triggers abort edits. *Limit:* truncation/full rewrite need an external checkpoint.
- **US-2.3** LLM provider interface with mock. *AC (met):* deterministic mock; no network in tests; key from env only; external needs explicit opt-in.
- **US-2.4** Agent base class with tracing. *AC (met):* every run writes AgentExecution + AuditEvent, including failures and timeouts.
- **US-2.5** Application state machine and human approval boundary ✅. *AC (met):* 11 states; invalid transitions rejected; agents cannot impersonate humans; approvals bound to recommendation version and data fingerprint.

## Epic 3 — Agent Orchestration (Phase 2 ✅, Phase 3 ✅)
- **US-3.1** LangGraph workflow ✅ (onboarding, credit, affordability, policy, underwriting, governance). *AC (met):* conditional routing; failed step takes the safe path; resumable from checkpoints. Phase 3 ✅: documents, parallel verification and KYC nodes added when integrations are configured.
- **US-3.2** Simulated bureau/KYC/income/core-banking adapters ✅. *AC (met):* labelled SIMULATED; synthetic only; adapters cannot import network libraries (tested).
- **US-3.3** Underwriting recommendation with rationale ✅. *AC (met):* outcome derives from policy findings; LLM text cannot change the outcome.
- **US-3.4** KYC & compliance screening ✅. *AC (met):* failed/unresolved KYC never reaches a recommendation. ⬜ Dedicated compliance-review lifecycle state (currently reuses `RETURNED_FOR_INFORMATION`).
- **US-3.5** Prompt-injection hardening for document content ✅. *AC (met for the committed corpus):* injected instructions never alter outcomes. ⬜ Larger adversarial corpus and fuzzing of the PDF parser.
- **US-3.6** Document Intelligence ✅ (text PDFs only). ⬜ Real-world PDF coverage / OCR / authenticity checks.
- **US-3.7** Duplicate submission prevention ✅.

## Epic 4 — API & Human Approval (Phase 4) ⬜
- **US-4.0** Replace the in-process credential check with real reviewer authentication (SSO/MFA, sessions, rate limiting). *AC:* unauthenticated decision attempts rejected at the API.
- **US-4.1** FastAPI endpoints for submit/status/recommendation. *AC:* schema validation; error model.
- **US-4.2** Human decision endpoint (service layer exists: `ApprovalService`). *AC:* requires named reviewer; agent identities rejected; reason mandatory.
- **US-4.3** Booking gate. *AC:* booking without approved decision returns an error and is audited.
- **US-4.4** Authentication for reviewers (demo-grade). *AC:* unauthenticated decision attempts rejected.

## Epic 5 — User Interface (Phase 5) ⬜
- **US-5.1** Officer console. *AC:* shows recommendation, findings, DBR, schedule; approve/decline/return.
- **US-5.2** Audit viewer. *AC:* filter by application; chain-integrity indicator.
- **US-5.3** Policy sandbox. *AC:* adjust thresholds on synthetic cases and see outcome shifts.

## Epic 6 — Evaluation & Responsible AI (Phase 6) ⬜
- **US-6.1** Evaluation harness with golden cases. *AC:* reproducible script; results saved with commit hash.
- **US-6.2** Fairness/consistency checks. *AC:* documented method; no unmeasured claims.
- **US-6.3** Expand the prompt-injection test set (Phase 3 ships a 6-category regression corpus). *AC:* reproducible, measured detection results saved with commit hash.
- **US-6.4** Docker packaging and release. *AC:* `docker run` serves API + UI offline with mock LLM.

## Epic 7 — Platform Quality (continuous)
- **US-7.1** CI lint + tests on push ✅. *AC:* workflow runs ruff and pytest.
- **US-7.2** Secret scanning ✅ (test + `scripts/scan_secrets.py` + CI step); dependency audit ✅ locally and defined in CI (⬜ not yet executed remotely). *AC:* CI fails on detected secrets or known-vulnerable dependencies.
- **US-7.3** Coverage gate ✅ (95% branch).
- **US-7.4** External audit anchoring — simulated ✅ (signed, chained checkpoints in a separate local store + CLI). ⬜ Real independent anchor (WORM/transparency log, KMS-held key). *AC for the real one:* hostile host administrator cannot forge history.
- **US-7.5** Multi-process concurrency tests ✅ (SQLite file, spawned processes). ⬜ Linux/CI run; Postgres design for scale.
- **US-7.6** Hash-locked dependencies ✅; ⬜ first remote CI run and Dependabot triage; ⬜ choose a project licence (none chosen).
