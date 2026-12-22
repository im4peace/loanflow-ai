# Architecture — LoanFlow AI

Status after Phase 2: the deterministic core, LLM abstraction, SQLite persistence, trusted approval boundary, agent framework,
five agents, LangGraph workflow and hash-chained audit are **implemented**. API, UI, document intelligence, KYC, loan booking
and Docker are **not** (Phases 3-6). Related: [WORKFLOW_STATE_MACHINE](WORKFLOW_STATE_MACHINE.md), [AGENT_DESIGN](AGENT_DESIGN.md),
[AUDIT_AND_TRACEABILITY](AUDIT_AND_TRACEABILITY.md), [AI_GOVERNANCE](AI_GOVERNANCE.md).

## 1. Principles
Deterministic core, advisory agents, human authority, full traceability, offline reproducibility.
The core (`domain`, `finance`, `policy`, `synthetic`) has no knowledge of LLMs, HTTP, workflow or databases.

## 2. Context
```mermaid
flowchart LR
    Officer[Loan Officer] -. Phase 4/5 .-> UI[API and UI - not built]
    UI -.-> SVC
    subgraph Implemented
      SVC[Services: Case / Lifecycle / Approval]
      ORCH[LangGraph WorkflowEngine]
      AG[Agents + AgentRunner]
      CORE[Deterministic core: finance + policy]
      LLM[LLM abstraction - mock default]
      DB[(SQLite: state, checkpoints, audit chain)]
    end
    SVC --> DB
    ORCH --> AG
    ORCH --> CORE
    ORCH --> SVC
    AG --> CORE
    AG --> LLM
    LLM -. explicit opt-in only .-> EXT[External LLM endpoint]
    classDef sim stroke-dasharray: 5 5;
    class EXT sim;
```
Not built yet: bureau, KYC, document and core-banking adapters (Phase 3+). Nothing in Phase 2 contacts a real banking system.

## 3. Layering and dependency rule (enforced by `tests/unit/test_architecture.py`)
```mermaid
flowchart TB
    ORCH[orchestration] --> AGR[agents/runner]
    ORCH --> WF[workflow]
    AGR --> AG[agents - pure]
    AGR --> PER[persistence]
    WF --> PER
    AG --> LLM[llm]
    AG --> CORE[domain, finance, policy]
    PER --> CORE
    WF --> CORE
    LLM -.imports no app layer.-> X1[ ]
    CORE -.imports nothing above.-> X2[ ]
```
Phase 3 adds `integrations/` (pure adapters; only `gateway.py` touches persistence) and `documents/` (pure parsing). Adapters and documents may not import any network library; the document and KYC agents may not import an LLM client; no working `book_loan`/`disburse` may exist (all AST-enforced).

Enforced rules: core imports no outer layer or banned library; `llm` imports no application layer or domain; `persistence` imports no agent,
workflow, llm, finance or policy code; agent modules except `runner.py` import neither persistence nor workflow nor sqlite3; only `workflow/approval.py` calls `apply_decision`.

## 4. Components
| Package | Responsibility |
|---|---|
| `domain` | models, enums, **lifecycle table**, material fingerprint |
| `finance`, `policy` | deterministic Decimal calculations and rule evaluation (Phase 1, unchanged) |
| `llm` | `LLMProvider`, mock, external adapter, `StructuredLLMClient` (Pydantic-validated, retried), factory, untrusted-text/secret helpers |
| `persistence` | `Database` (nested transactions), migrations, repository ports, SQLite repositories, audit chain verification |
| `workflow` | `IdentityService` (trusted principals), `LifecycleService`, `ApprovalService`, `CaseService`, checkpoint store |
| `agents` | `BaseAgent` contract, `AgentRunner`, five agents, typed schemas |
| `orchestration` | `Services` composition root, `WorkflowEngine` (LangGraph) |

## 5. Application lifecycle and workflow
See [WORKFLOW_STATE_MACHINE](WORKFLOW_STATE_MACHINE.md) for the 11-state machine, full transition/authorization table and the generated
routing graph. In summary, the graph runs `onboarding, credit, affordability, policy, underwriting, human_review_queue, governance`, with
branches to `manual_action` (missing information), `ineligible_end` (hard policy failure) and `safe_failure` (any agent or step failure).
**The furthest the system can move a case on its own is `PENDING_HUMAN_REVIEW`.**

## 6. Human approval boundary
```mermaid
sequenceDiagram
    participant H as Human reviewer
    participant I as IdentityService
    participant A as ApprovalService
    participant L as LifecycleService
    participant D as SQLite
    H->>I: authenticate(id, credential)
    I-->>H: Principal (HMAC token, role)
    H->>A: decide(principal, app, rec id, rec version, fingerprint, outcome, reason)
    A->>I: require_human(role in decider roles)
    A->>D: state == PENDING_HUMAN_REVIEW? latest recommendation? fingerprint still current? policy passed?
    A->>D: BEGIN: insert decision (unique per recommendation)
    A->>L: apply_decision (decision transition)
    L->>D: compare-and-set status + audit event
    A->>D: audit HUMAN_DECISION_RECORDED, COMMIT
```
The reviewer name stored in the decision comes from the **verified principal**, never from a caller-supplied string. The decision binds the
recommendation id **and version** and the **material-data fingerprint**, so a changed application, superseded recommendation, or different
reviewed data is rejected as stale.

## 7. Key decisions
| # | Decision | Rationale |
|---|---|---|
| ADR-1..12 | (Phase 1) Pydantic frozen models; Decimal money; schedule as source of truth; reducing and flat; TOML policy; HARD vs REFER findings; policy returns no approval; hash-chained audit events; synthetic ids; tzdata; minimal runtime deps; calendar-month age maths | see Phase 1 |
| ADR-13 | Replace `ApplicationStatus` with the 11 Phase 2 states (removed BOOKED/DISBURSED/WITHDRAWN/IN_REVIEW/PENDING_HUMAN_DECISION) | Required lifecycle; booking is out of scope. A deliberate breaking change; Phase 1 tests were unaffected |
| ADR-14 | Transition table is pure domain data; services enforce it | Exhaustively testable without a database |
| ADR-15 | Principals: HMAC-verified human identity from `IdentityService`; agents/system get unverified principals that can never satisfy `require_human` | Agents cannot impersonate humans by passing names |
| ADR-16 | Decision transitions only via `ApprovalService`; `LifecycleService.transition` refuses them | One reviewed code path for binding outcomes |
| ADR-17 | Approval binds recommendation version + material fingerprint; amendments reopen validation | Stale approvals are rejected |
| ADR-18 | Agents are pure; `AgentRunner` owns persistence, retries, timeout, idempotency | Safe to abandon a timed-out thread; one place for guarantees |
| ADR-19 | LLM output is narrative only; outcome is a deterministic function | LLM cannot affect credit outcome |
| ADR-20 | SQLite with JSON payload columns plus indexed key columns; hand-written repositories, no ORM | Few dependencies; parameterised SQL; simple migrations |
| ADR-21 | Own checkpoint table instead of `langgraph-checkpoint-sqlite` | One database, transactional with business data, no extra dependency; trade-off: not LangGraph's native resume |
| ADR-22 | Global audit chain with segment verification | Simple, verifiable; serialises writers (acceptable for demo) |
| ADR-23 | LangSmith tracing forced off by default | Prevent accidental data egress via a transitive dependency |
| ADR-24 | Optimistic concurrency via `version` columns (applications, workflow state) | Detect lost updates without long locks |

## 7a. Phase 3 decisions
| ID | Decision | Reason |
|---|---|---|
| ADR-25 | Adapters are pure; a separate gateway owns persistence, idempotency and audit | Same reason as pure agents: a timed-out worker can be abandoned safely; I/O stays on one thread |
| ADR-26 | Simulation is the only integration mode; `build_suite(mode != "simulation")` raises; adapters cannot import network libraries | "No live calls" is structural, not configuration |
| ADR-27 | Document parser written in-repo (text PDFs only) | Avoids a PDF dependency and its attack surface; narrow scope documented; real-world PDFs are rejected, not guessed |
| ADR-28 | Document agent is rule-based with no LLM | Raw document text can never reach a model |
| ADR-29 | New graph stages exist only when `Services.integrations` is set | Phase 2 behaviour and tests unchanged; adoption is explicit |
| ADR-30 | `verification` and `kyc` are not checkpoint-skippable; failed integration calls are never cached | A resumed run must retry what failed; idempotency makes re-running cheap |
| ADR-31 | Compliance referral reuses `RETURNED_FOR_INFORMATION`; confirmed block uses `POLICY_INELIGIBLE` | Lifecycle (constraint #17) unchanged; a dedicated state is a backlog item |
| ADR-32 | Only an employer-verified figure becomes an `IncomeAssessment` | Unverified income must never be silently accepted |
| ADR-33 | Dedupe check + insert in one `BEGIN IMMEDIATE` transaction | Safe across threads and processes |
| ADR-34 | Signed, chained audit checkpoints in a separate store (simulated external anchor) | Detects truncation/rewrite; documented as NOT an independent trust boundary |
| ADR-35 | Hash-locked, universal lock files via `uv pip compile`; CI installs with `--require-hashes` | Reproducible builds and supply-chain visibility |

## 8. Simulated vs real
All bureau, income, identity, screening and core-banking data is synthetic and labelled `SIMULATED_*`/`SYN-`; none of it implements an official AECB, identity-service or Temenos T24 API. The only potentially external call is the LLM
adapter, disabled unless explicitly configured. Phase 2 sends only structured, non-identifying facts to a model.
