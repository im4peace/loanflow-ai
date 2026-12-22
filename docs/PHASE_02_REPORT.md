# Phase 2 Report — Orchestration Foundation

All figures below were **measured** on 2026-12-22 on the development machine (Windows 11, Python 3.14.7). Nothing is estimated.
No accuracy, business-impact, performance or production-readiness claim is made.

## 1. Implementation summary
| Area | Delivered |
|---|---|
| LLM abstraction | `LLMProvider` interface; deterministic `MockLLMProvider` (default, scripted failures); opt-in OpenAI-compatible `ExternalLLMProvider` (https-only, key never logged); `StructuredLLMClient` with Pydantic validation, bounded retries, token and latency totals; untrusted-text and secret-redaction helpers |
| Persistence | SQLite via hand-written parameterised repositories behind ABC ports; nested transactions (savepoints); 3 ordered migrations; optimistic concurrency on applications and workflow state; idempotency via unique keys |
| State machine | 11 states, 21 legal transitions, actor-type authorization; pure table in `domain/lifecycle.py` |
| Human approval | `IdentityService` (HMAC-verified principals) + `ApprovalService`; decisions bind recommendation id/version and a material-data fingerprint; amendments invalidate stale work |
| Agent framework | `BaseAgent` (pure) + `AgentRunner`: idempotent keys, retries, thread-based timeout, stale-run reaping, data-minimised `AgentExecution` records + audit events |
| Agents | Onboarding, Credit Assessment, Income & Affordability, Underwriting, Audit & Governance |
| Orchestration | LangGraph graph with conditional routing, safe-failure path, per-step checkpoints, resume, idempotent re-run |
| Audit integrity | Append-only hash-chained log, canonical serialization, transactional append, `verify_chain` (full, segment, trusted-head modes), DB triggers blocking UPDATE/DELETE |
| Out of scope (not built) | document processing, external KYC, loan booking/disbursement, API, UI, Docker |

## 2. Architecture decisions
See ARCHITECTURE.md ADR-13 to ADR-24. The consequential ones:
- **Breaking change:** `ApplicationStatus` was replaced by the 11 requested states (BOOKED/DISBURSED etc. removed). Justified because the requested lifecycle is incompatible and booking is out of scope. All 103 Phase 1 tests still pass unchanged.
- **Other Phase 1 model changes** were additive with defaults (`AgentExecution`, `UnderwritingRecommendation`, `ApprovalDecision`, `AuditEvent.sequence`), so Phase 1 construction code is unaffected.
- **Own checkpoint table** instead of `langgraph-checkpoint-sqlite` (transactional with business data, one fewer dependency).
- **Agents pure; runner owns persistence**, so a timed-out worker thread can be abandoned safely.
- **LLM narrative cannot affect outcomes**; failures degrade to deterministic text.

## 3. Files
Created (src): `domain/{lifecycle,fingerprint}.py`; `llm/{base,mock,external,structured,factory,safety}.py`;
`persistence/{db,errors,migrations,interfaces,sqlite_repos,container,audit_verify}.py`;
`workflow/{identity,errors,audit,lifecycle_service,approval,case_service,checkpoint}.py`;
`agents/{base,runner,schemas,_narrative,onboarding,credit,affordability,underwriting,governance}.py`;
`orchestration/{services,graph}.py`.
Modified (src): `domain/{enums,models}.py`, `config.py`, `synthetic/generator.py`, `orchestration/__init__.py`, package `__init__`s.
Created (other): `.gitattributes`, `scripts/run_demo.py`, tests `test_{lifecycle,llm,persistence,audit_integrity,workflow_services,agent_framework,agents,orchestration,no_secrets}.py`,
docs `AGENT_DESIGN, WORKFLOW_STATE_MACHINE, AUDIT_AND_TRACEABILITY, TEST_STRATEGY, PHASE_02_REPORT`.
Modified (other): `pyproject.toml`, `.env.example`, `.github/workflows/ci.yml`, `tests/conftest.py`, `test_architecture.py`, README, CLAUDE.md, ARCHITECTURE, PRD, BACKLOG, AI_GOVERNANCE.
Size: 4,055 source lines, 3,282 test lines (`git ls-files` line counts).

## 4. Measured results
| Gate | Result |
|---|---|
| `ruff check .` | All checks passed |
| `ruff format --check .` | All files formatted |
| `pytest -q` | **425 passed, 0 failed, 0 skipped** (Python 3.14.7, ~5 s; no warnings remain) |
| Phase 1 regression | the original 103 tests are included and pass |
| Coverage (`--cov=loanflow`, branch on) | **98.55%** (1,796 statements, 14 missed; 344 branches, 17 partial). Gate: 95% |
| Python 3.13.2 | 423 passed when run (before 2 later tests were added), coverage 98.67% |
| Python 3.11 / 3.12 | **not run locally** (not installed); covered only by the CI matrix, which has not run because nothing is pushed |
| `pip check` | No broken requirements |
| `pip-audit` (3.13 test venv) | 0 vulnerabilities in project dependencies; 12 reported in `pip 24.3.1`, the venv's bundled installer, not a project dependency |
| Secret scan | `test_no_secrets` (6 patterns over all non-ignored files) passes; `git grep` finds none; `.env` is ignored and untracked |

Tests per file: calculations 49, lifecycle 136, workflow services 34, llm 33, agents 33, policy 31, orchestration 27, persistence 19, agent framework 17,
models 16, audit integrity 14, architecture 9, synthetic 5, secrets 2.

**Coverage exclusions (complete list):** `# pragma: no cover` on the real HTTP transport `llm/external._urllib_transport`; the standard `exclude_also` patterns
(`TYPE_CHECKING`, `NotImplementedError`, `@abstractmethod`). No file is omitted. Unexecuted lines: `agents/runner.py` 66-67, `domain/models.py` 68,
`llm/mock.py` 48, `persistence/{audit_verify 38, migrations 125, sqlite_repos 109, container 26->28}`, `policy/config.py` 44/59, `policy/engine.py` 69-71/85, and 6 partial branches in `orchestration/graph.py`.

## 5. Sample end-to-end trace (`python scripts/run_demo.py`, real output; ids elided)
```
application <uuid>  [synthetic, simulated]

workflow -> status=pending_human_review checkpoint=awaiting_human
steps completed: onboarding, credit, affordability, policy, underwriting

agent executions
  customer_onboarding    succeeded  retries=0 tokens=0    provider=none
  credit_assessment      succeeded  retries=0 tokens=111  provider=mock
  income_affordability   succeeded  retries=0 tokens=0    provider=none
  underwriting           succeeded  retries=0 tokens=99   provider=mock
  audit_governance       succeeded  retries=0 tokens=0    provider=none

recommendation v1: recommend_approve (advisory; human must decide)
   - Credit risk band: low. Summary of supplied facts. active facilities: 2; credit score: 720; missed payments 12m
   - Debt burden ratio 0.2761 vs cap 0.50; monthly repayment AED 4522.27.
   - Advisory outcome: recommend_approve. A human decision is required.
   - AI-generated narrative (unverified, non-binding): Summary of supplied facts. advisory outcome: recommend_appro

human decision by 'Demo Reviewer': approved -> status=approved

audit trail
  #1   application_submitted    system system
  #2   state_transition         system system
  #3   state_transition         system system
  #4   agent_executed           agent  customer_onboarding
  #5   state_transition         system system
  #6   agent_executed           agent  credit_assessment
  #7   agent_executed           agent  income_affordability
  #8   policy_evaluated         system system
  #9   state_transition         system system
  #10  agent_executed           agent  underwriting
  #11  recommendation_issued    agent  underwriting
  #12  state_transition         system system
  #13  workflow_checkpoint      system system
  #14  agent_executed           agent  audit_governance
  #15  governance_check         agent  audit_governance
  #16  human_decision_recorded  human  rev-001
  #17  state_transition         human  rev-001

audit chain verification: ok=True events=17 head=<hash>...
```

## 6. Human-approval control verification
Each row is an executed test, not an assertion of design.
| Attempt | Result |
|---|---|
| Any of the 9 agent identities, or SYSTEM, calls `decide` | `AccessDeniedError`; state unchanged; `access_denied` audit event |
| Hand-built HUMAN principal: no token / wrong token / agent-name id / real auditor token replayed with role `loan_officer` | all four `AccessDeniedError` |
| Authenticated `auditor` (read-only role) | `AccessDeniedError` |
| `LifecycleService.transition(PENDING_HUMAN_REVIEW -> APPROVED/REJECTED/RETURNED)` even by a real human | `DecisionRequiresApprovalServiceError` |
| `apply_decision` with an agent, a non-decision edge, or the wrong state | refused (3 variants) |
| Decide using an old recommendation id/version, or a wrong fingerprint | `StaleApprovalError` |
| Application or credit data changed after the recommendation | `StaleApprovalError`; amendment moves case to `VALIDATING` and clears the checkpoint |
| Decide when policy result is missing or failed | `ApprovalError` |
| Second decision on the same recommendation | `ApprovalError` (state) and DB unique constraint |
| Failure mid-decision | everything rolled back: no decision row, no state change, no audit event |
| Workflow over 150 synthetic cases | final states only PENDING_HUMAN_REVIEW / POLICY_INELIGIBLE / RETURNED_FOR_INFORMATION / FAILED; **0 approvals**; no APPROVED/REJECTED |

## 7. Audit integrity verification
Chain detects content edits, forged-hash edits (next link breaks), deletions, reordering, duplicate ids, unreadable payloads, and column/payload disagreement.
**It does not detect tail truncation or a fully recomputed chain without a trusted external checkpoint** (both demonstrated in tests). The demo run's 17-event chain verifies `ok=True`.

## 8. Known limitations and security risks
1. **Authentication is a demo-grade in-process credential check.** No MFA, sessions, lockout, rate limiting. Required before any API (Phase 4).
2. **No true in-process privilege boundary.** Any code in the same Python process can call internal methods or read the secret; the controls stop agents/mistakes on designed paths, not hostile code.
3. **Audit log is tamper-evident only** and has no external anchor; the SQLite file is unencrypted and anyone with file access can bypass application controls.
4. **LLM narrative text is not fact-checked.** It is labelled "unverified", bounded, and cannot change outcomes, but it could contain wrong statements shown to a reviewer. The mock produces only a templated rendering of facts; **real-model behaviour has not been evaluated**.
5. **Real HTTP transport is untested** (needs a live endpoint). Adapter logic is tested through an injected transport.
6. **Thread timeout cannot kill a stuck worker**; it is abandoned and its result ignored. LLM token usage of failed attempts is not recorded.
7. **Global audit chain serialises writers**; SQLite single-writer only; no multi-process tests.
8. **Supply chain:** `langgraph` adds ~15 transitive packages (langchain-core, langsmith, httpx, requests, pyyaml, ...). LangSmith tracing is forced off by default, but an operator can enable it.
9. **Policy values, credit bands and thresholds are illustrative**, unvalidated and unreviewed for fairness. Age is used in eligibility; no disparate-impact analysis exists.
10. Onboarding checks only what typed models cannot guarantee (presence of credit/income data, employer, product, DOB plausibility); there is no document or identity verification.
11. Synthetic data generator is simple; the 150-case property test shows route coverage, not realistic population behaviour.
12. **Git:** commits `d2812ef` through `82ea6c1` are not individually green: their tests/graph import `persistence/audit_verify.py`, which was committed afterwards in `a87c152`. The branch head is green. History was not rewritten.
13. CI has not run (no push). The 95% coverage gate and Python 3.11/3.12 matrix cells are untested remotely.

## 9. Recommended Phase 3 plan
1. Simulated bureau, KYC/sanctions and core-banking adapter interfaces with synthetic fixtures, clearly labelled simulated.
2. KYC & Compliance agent as a graph node; failed or pending KYC blocks the recommendation.
3. Document Intelligence agent over synthetic documents; all text through `wrap_untrusted`; prompt-injection test corpus asserting outcomes never change.
4. Dependency audit in CI; pin and lock dependencies (`pip-compile`/hashes).
5. External audit checkpoint publisher plus a scheduled verifier using `expected_head`.
6. Multi-process concurrency tests (parallel runs, parallel decisions); record token usage on failed attempts.
7. Optional real-LLM smoke test behind an explicit environment flag (never in CI), with a response-consistency check for narrative text.
Phase 4 prerequisites noted: real authentication, then the FastAPI surface and simulated booking behind the approval gate.
