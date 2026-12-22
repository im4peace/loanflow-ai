# Integration Test Strategy (Phase 3)

All tests run offline: mock LLM, simulated adapters, in-memory or temp-file SQLite, generated PDFs.
No paid API, network or real data is involved (CLAUDE.md #9). Numbers are in `PHASE_03_REPORT.md`.

## 1. Layers

| Layer | Files | What it proves |
|---|---|---|
| Adapter contracts | `test_integrations.py` | every scenario, determinism, timeouts, bounded retries + backoff, non-retry of invalid payloads (payload not echoed), per-subject overrides, circuit-breaker state machine incl. half-open single trial, gateway idempotency, failed-call-not-cached, parallel fan-out wall-clock, lost-race reuse |
| Document handling | `test_documents.py` | filename/type/size validation, bomb, active content, truncation, corrupt streams, classification, extraction, invalid money, consistency, six-category injection corpus |
| Agents & routing | `test_phase3_workflow.py` | KYC matrix (12 combinations), document agent, credit/affordability contracts, 15 integration-outcome routings, recovery after failure, duplicate prevention, authority boundaries, stale recommendation, core-banking simulation |
| Scenarios | `scenarios.py` + parametrised test | the ten end-to-end scenarios assert final status **and** the recorded reason |
| Audit | `test_audit_checkpoints.py`, `test_audit_integrity.py` | checkpoint round trip, tail truncation, consistent rewrite, forged/reordered checkpoints, wrong key, refusal to anchor corrupt/empty logs, CLI exit codes |
| Concurrency | `tests/integration/test_multiprocess.py` | 4 spawned OS processes x 25 appends on one SQLite file: contiguous sequence, valid chain, then truncation caught; 4 processes submit the same case: exactly one application |
| Architecture / governance | `test_architecture.py`, `test_dependency_governance.py`, `test_no_secrets.py` | no-network adapters, pure documents package, no booking path, tracing off, lock files with hashes, CI least privilege, secret scanner detects planted secrets |

## 2. Principles

* **Fail the safe way is the assertion.** Failure-path tests assert the case never reaches underwriting and no decision exists, not merely that "something failed".
* **Reason, not only status.** Several routes end in `RETURNED_FOR_INFORMATION`; the scenario harness requires the specific reason code (this caught a real bug during development: onboarding rejected every integration-mode case before any verification ran, so five scenarios "passed" for the wrong reason).
* **Real processes for concurrency.** Threads share a connection; spawned processes do not.
* **Simulated attacker capability is explicit.** Audit tests drop the DB triggers to model a privileged attacker, then show which attacks the checkpoint catches.
* **No invented metrics.** Detection quality of the injection patterns is not measured and not claimed.

## 3. Gaps

* No fuzzing or property-based tests of the PDF parser.
* Timeouts use real (short) sleeps (`timeout_s=0.05`); a loaded CI runner could in principle make a
  timing assertion flaky. The parallelism test asserts `elapsed < 0.65 s` for three 0.25 s calls.
* Multi-process tests cover SQLite file locking on the development OS only (Windows); Linux CI
  behaviour is unverified until the remote workflow runs.
* Real network failure modes (partial reads, TLS errors, DNS) cannot be tested against simulations.
* The remote GitHub Actions workflow has **never run**.
