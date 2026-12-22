# Test Strategy

## 1. Principles
Offline and deterministic: no network, API key, or paid service. Money is asserted as exact `Decimal`. Every control has a test that tries to break it.
Mock LLM provider by default; failures are injected (`script=[LLMTimeoutError(...)]`, malformed strings, fake transport). Tests never print or store real data.

## 2. Layers
| Layer | Files | Focus |
|---|---|---|
| Finance / policy / models (Phase 1, unchanged) | `test_calculations`, `test_policy`, `test_models`, `test_synthetic` | boundaries, invalid inputs, immutability |
| Lifecycle | `test_lifecycle` | all state pairs, actor authorization, fingerprint sensitivity |
| LLM | `test_llm` | structured validation, retry/exhaustion, timeouts, malformed envelopes, key never leaked, factory opt-in, untrusted-text handling |
| Persistence | `test_persistence` | round-trips, rollback and savepoints, optimistic concurrency, uniqueness/idempotency, migrations, SQL-injection-safe parameters |
| Audit integrity | `test_audit_integrity` | chain, modification, removal, reordering, truncation and rewrite limits |
| Workflow services | `test_workflow_services` | unauthorized approval, agent impersonation, forged tokens, role checks, stale approval, double decision, rollback |
| Agent framework | `test_agent_framework` | success/failure, retries, exhaustion, timeout, duplicates, stale reaping, minimisation |
| Agents | `test_agents` | each agent's rules; LLM cannot change outcomes; missing data not invented |
| Orchestration | `test_orchestration` | end-to-end, routing, failure path, retry, crash-resume at 5 points, amendment, 150-case property test |
| Architecture / hygiene | `test_architecture`, `test_no_secrets` | import boundaries, `apply_decision` caller, tracing default, secret patterns |

## 3. Requirement traceability
| Required test | Where |
|---|---|
| Valid and invalid state transitions | `test_lifecycle` (parametrised over every pair) |
| Unauthorized approval | `test_agent_cannot_approve`, `test_authenticated_but_unauthorized_role_cannot_decide` |
| Agent impersonation | `test_agent_impersonating_human_with_forged_identity_fails` (4 forgery styles) |
| Stale approval | `test_wrong_*_stale`, `test_material_change_behind_the_back...`, `test_superseded_recommendation...`, `test_material_amendment_triggers_rerun...` |
| Structured model output | `test_structured_*`, `test_credit_malformed_llm_output_falls_back` |
| Missing-information routing | `test_missing_credit_report_routes_to_manual_action` and its siblings |
| External provider failure | `test_external_http_failures`, `test_external_timeout_propagates_and_retries`, `test_external_provider_failure_does_not_break_workflow` |
| Retry exhaustion | `test_structured_retry_exhaustion`, `test_retry_exhaustion_fails_safely` |
| Agent timeout | `test_timeout_is_recorded_and_retried`, `test_agent_timeout_takes_safe_path` |
| Duplicate execution | `test_duplicate_execution_returns_cached_without_rerun`, `test_concurrent_running_duplicate_is_blocked` |
| Persistence round-trip | `test_round_trip_all_entities` etc. |
| Transaction rollback | `test_transaction_rollback_on_error`, nested variants, `test_failed_decision_rolls_back_everything` |
| Audit integrity | `test_audit_integrity.py` |
| End-to-end synthetic workflow | `test_end_to_end_happy_path_stops_at_human_review`, 150-case property test |
| Checkpoint and resume | `test_crash_and_resume_matches_uninterrupted_run[5 crash points]` |

## 4. Coverage gate
`pytest --cov=loanflow` with `[tool.coverage.report] fail_under = 95` (line **and branch** coverage; configured in `pyproject.toml`, enforced in CI).
**Exclusions, in full:**
1. `# pragma: no cover` on `llm/external._urllib_transport`: the real HTTP call. It performs network I/O and is intentionally never invoked by tests.
2. `exclude_also`: `if TYPE_CHECKING:`, `raise NotImplementedError`, `@abstractmethod` lines.
3. Placeholder packages `api/` and `ui/` contain no statements. Nothing else is omitted; no files are excluded from measurement.
Measured values are in PHASE_02_REPORT.md. Coverage measures executed lines, not the quality of assertions.

## 5. Known gaps
No concurrency/stress tests with multiple processes; no real-LLM tests; no mutation testing; Python 3.11 and 3.12 are only exercised in CI (not run locally);
no performance benchmarks were run, so no performance claims are made.

## Phase 5 additions
* `tests/unit/test_eval_*.py`, `test_grounding_guard.py`, `test_decision_inputs.py`: evaluation engine, providers (gating), governance workflow, scorer, structural fairness and container checks.
* `tests/api/test_evaluation_api.py`, `tests/ui/test_evaluation_ui.py`: RBAC and rendering of stored runs only.
* `tests/e2e/`: Playwright against real API + Streamlit on loopback (`pip install -e .[e2e]`; CI sets `LOANFLOW_REQUIRE_E2E=1`).
* Evaluation metrics are separate from test coverage; coverage is never reported as model accuracy.
