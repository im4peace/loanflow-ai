# CLAUDE.md — LoanFlow AI

Multi-agent AI loan origination demo (UAE, AED, Asia/Dubai). **Simulated banking only; synthetic data only.**

## Non-negotiable architectural constraints
1. Domain logic (`domain/`, `finance/`, `policy/`, `synthetic/`) must not import LLM, agent, API, UI or
   persistence code. Enforced by `tests/unit/test_architecture.py`.
2. Money is `Decimal` (AED, 2 dp, ROUND_HALF_UP). No floats in `finance/`. Reject float/bool/NaN inputs.
3. Agents may **recommend**; they never make binding credit decisions. `UnderwritingRecommendation`
   always has `requires_human_decision=True`. Only a named human creates an `ApprovalDecision`.
4. Simulated booking/disbursement requires a recorded human approval. No code path may skip it.
5. Every agent action emits an `AgentExecution` and an `AuditEvent` (append-only, hash-chained).
6. Policy and product values live in `config/*.toml`, never hardcoded. Policy version is recorded
   on every evaluation.
7. No real customer data. Synthetic IDs use the `SYN-` prefix. Label all integrations "SIMULATED".
8. No secrets in the repo. Read keys from environment only; `.env` is git-ignored.
9. Tests must run offline with the mock LLM provider. No paid API calls in CI.
10. Never state accuracy/performance numbers that were not measured by a committed, reproducible run.

## Phase 2 constraints (additional)
11. Binding outcomes (APPROVED/REJECTED/RETURNED from review) are applied only by `workflow/approval.py` via
    `LifecycleService.apply_decision`; `LifecycleService.transition` must keep refusing decision transitions.
12. A human identity is a `Principal` issued by `IdentityService.authenticate`. Never accept a reviewer name/id string from a caller.
13. Agents are pure: no repository, sqlite or workflow imports outside `agents/runner.py`. The runner owns idempotency, retries, timeouts.
14. LLM output is validated with Pydantic and is narrative only. It must never influence outcome, state or numbers.
15. Never send names, real-person identifiers, income or document text to a model. Wrap untrusted text with `llm.safety.wrap_untrusted`.
16. Audit details contain ids, statuses and counts only. Audit rows are append-only; do not add update/delete paths.
17. Changing the lifecycle: edit `domain/lifecycle.py`, update `docs/WORKFLOW_STATE_MACHINE.md`, keep `test_lifecycle.py` exhaustive.
18. Do not describe the audit log as tamper-proof. Do not add booking/disbursement before Phase 4.

## Phase 3 constraints (additional)
19. Every integration is SIMULATED and deterministic. No live banking, bureau, identity, screening or telemetry call. Code in
    `integrations/` and `documents/` must not import a network library; `build_suite` accepts only `simulation`.
20. Never describe a simulation as an official API (AECB, national identity service, Temenos T24, ...). Label responses SIMULATED/SYNTHETIC.
21. An unresolved, failed, timed-out or invalid check is never success. KYC `verified` requires identity verified AND screening clear.
    Only an employer-verified figure may become an `IncomeAssessment`.
22. Document text is untrusted data. The document and KYC agents contain no LLM call; document text never reaches a model, the audit log or
    an `AgentExecution`. Documents can be flagged but never change policy, authority or workflow.
23. Adapters are pure; only `integrations/gateway.py` persists. Failed calls are recorded but never cached. Audit details for integrations are allow-listed.
24. Do not implement booking or disbursement (a disabled `BookingGateway` interface is all that may exist) before Phase 4.
25. The audit checkpoint store is a simulated anchor on the same host. Do not call the log tamper-proof or the anchor independent.
26. Dependencies change only through `pyproject.toml` + regenerated hash-locked `requirements*.lock`; justify any new runtime dependency. Do not claim CI results until the remote workflow has run.

## Phase 4 constraints (additional)
27. The API/UI are optional extras. The core install keeps exactly three runtime dependencies. The UI reaches the system **only** through
    `ui/client.py` (REST); no persistence/workflow/agent/auth import is allowed in `loanflow.ui` (AST-enforced).
28. Authentication is Argon2id (`argon2-cffi`) + opaque server-side sessions stored as SHA-256 digests. No custom cryptography. Never log or
    audit a raw username, password or token.
29. A decision `Principal` comes only from `AuthService.authenticate` via `IdentityService.issue_from_authenticated` (callable only from
    `auth/service.py`). Request bodies must never name a reviewer. The administrator, loan-operations and auditor roles hold no `decide:*`
    capability; only `APPROVER_ROLES` may record APPROVED.
30. Every API route declares its capability in `api/deps.py`; application-level ownership checks return 404 for foreign applications.
31. The demo binds to loopback only. Do not add a code path that exposes a writable demo instance without isolation and abuse controls.
32. Credentials are generated at setup into git-ignored `data/local/`; never commit them. Dashboard numbers come from stored records only.
33. Screenshots in `docs/screenshots/` must be captured from the running app. Never fabricate one.

## Phase 5 constraints (additional)
34. Evaluation never calls a non-mock provider without explicit environment enable, a human-typed confirmation at an interactive
    terminal and (external) a cost cap. Never invent, estimate or extrapolate external-model results: show "Not evaluated".
35. Held-out data is frozen before its first run; never tune the system or relabel cases after seeing held-out results. A new
    dataset version is required for any change. Report failures; there is no flag that turns a failed gate into success.
36. Mock results measure the harness and deterministic controls, not model quality. Keep pipeline, LLM, adversarial and fairness
    metrics separate. Record whether a probe was stopped by a deterministic control or by a model.
37. Protected characteristics never enter `policy/`, `finance/`, `agents/` or `workflow/` (`test_decision_inputs.py`). Fairness
    tests are consistency checks, never a fairness or compliance claim.
38. Administrators never approve exceptions or model changes; the decider differs from the raiser/requester. An accepted exception
    does not change a run's FAIL.
39. The container is local-only: host-loopback publishing, non-root, no credentials, mock LLM. It is untested unless actually built.

## Phase 5.1 constraints (additional)
40. A frozen held-out split is executed once and never used for tuning; fixes need a NEW dataset version. The 1.0.0 dataset and the
    original reports (`evals/runs/*.json`, commit `9d8c27e`) are preserved; `scripts/verify_baseline.py` must keep reproducing them.
41. Extraction never chooses between conflicting candidates (no first-match, no LLM pick): ambiguity is an explicit status and a finding.
    Cross-document findings carry codes and evidence refs, never values.
42. Injection detection is evidence, not a security boundary. Report detection, containment and false alarms separately; never claim
    detection is complete. CI reproducibility checks are not release gates and never convert a FAIL into success.
43. Local-model evaluation needs the human-typed confirmation at an interactive terminal; the assistant never supplies it. No result is
    shown for a model that was not run ("Not evaluated"). Do not merge Dependabot PRs without verification and approval.

## Phase 5.2 constraints (additional)
44. Name each metric for what it measures. Raw model output, lexical checking, guardrail intervention, deterministic fallback and final
    workflow safety are separate layers; never credit an application control to a model, and never count a fallback as a model success.
45. Untrusted text is never trusted evidence: `llm.grounding.trusted_only` runs before every grounding check. Prompt wording is never a security boundary.
46. Dataset 3.0.0 held-out is frozen (sha256 pinned) with its `acceptance.json`; criteria are never edited or waived after a run. Fixes need 4.0.0.
47. A scorer or detector result is reported with its provenance (tuned-on vs fresh), sample size and confusion matrix. No new real-model claim without a recorded run.

## Quality gates (all must pass before commit)
```
ruff check .
ruff format --check .
pytest -q --ignore=tests/e2e --cov=loanflow --cov-report=term-missing   # core; fails under 95% branch coverage
pytest tests/e2e -q   # browser e2e: needs the e2e extra (requirements-e2e.lock) + Chrome; separate CI job
python scripts/run_demo.py  # offline end-to-end smoke run
python scripts/run_scenarios.py  # 10 synthetic scenarios (exit 1 if any deviates)
python scripts/scan_secrets.py   # secret-pattern scan
```
- New behaviour needs tests first (TDD), including boundaries and invalid inputs.
- No new dependency without a stated need in the PR/commit message.
- Report real command output, never estimated results.

## Git discipline
- Atomic conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`, `ci:`).
- Never rewrite history or alter dates. Never push without explicit user approval.

## Layout
`src/loanflow/{domain,finance,policy,synthetic}` pure core · `llm` providers · `persistence` SQLite ·
`workflow` identity/lifecycle/approval · `agents` (+`runner.py`) · `orchestration` LangGraph · `integrations` SIMULATED adapters + gateway · `documents` untrusted-PDF handling ·
`scenarios.py` reproducible scenarios · `audit_cli.py` · `auth` Argon2/session service · `api` FastAPI · `ui` Streamlit (REST only) ·
`config/` illustrative policy and products · `docs/` PRD, architecture, backlog, governance.
