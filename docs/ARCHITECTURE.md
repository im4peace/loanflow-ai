# Architecture — LoanFlow AI

## 1. Principles
Deterministic core, advisory agents, human authority, full traceability, offline reproducibility.
The core (`domain`, `finance`, `policy`, `synthetic`) has no knowledge of LLMs, HTTP or databases.

## 2. Context
```mermaid
flowchart LR
    Officer[Loan Officer] --> UI[Streamlit UI]
    UI --> API[FastAPI]
    API --> ORCH[LangGraph Orchestrator]
    ORCH --> AG[Specialist Agents]
    AG --> CORE[Deterministic Core<br/>finance + policy]
    AG --> LLM[LLM Provider<br/>mock by default]
    AG --> SIM[Simulated Bureau / KYC / Core Banking]
    ORCH --> DB[(SQLite<br/>state + audit log)]
    classDef sim stroke-dasharray: 5 5;
    class SIM sim;
```
Dashed = simulated external system. Layers marked later than Phase 1 are not yet implemented.

## 3. Layering and dependency rule
```mermaid
flowchart TB
    UI --> API --> ORCH[agents / orchestration] --> CORE[domain · finance · policy]
    ORCH --> LLM[llm providers]
    ORCH --> PERSIST[persistence]
    PERSIST --> CORE
    LLM -.must not import.-> CORE
    CORE -.imports nothing above.-> ORCH
```
Dependencies point toward the core. `tests/unit/test_architecture.py` fails the build if the core imports
an outer layer or a banned library.

## 4. Agents
| Agent | Responsibility | Uses LLM? | Binding? |
|---|---|---|---|
| Loan Orchestrator | Routes the case, enforces step order and the human gate | No (graph logic) | No |
| Customer Onboarding | Collects/validates applicant data | Optional (dialogue) | No |
| Document Intelligence | Extracts fields from documents | Yes (mock offline) | No |
| KYC & Compliance | Screens against simulated KYC/sanctions data | No | No |
| Credit Assessment | Reads simulated bureau report | No | No |
| Income & Affordability | Verifies income, runs deterministic DBR | No | No |
| Underwriting | Combines policy findings into a **recommendation** and rationale | Narrative only | **No** |
| Loan Booking | Simulated booking/disbursement, only after human approval | No | Gated |
| Audit & Governance | Writes audit events, checks invariants | No | No |

## 5. Application lifecycle
```mermaid
stateDiagram-v2
    [*] --> SUBMITTED
    SUBMITTED --> IN_REVIEW: orchestrator starts
    IN_REVIEW --> PENDING_HUMAN_DECISION: recommendation issued
    PENDING_HUMAN_DECISION --> APPROVED: human approves
    PENDING_HUMAN_DECISION --> DECLINED: human declines
    PENDING_HUMAN_DECISION --> IN_REVIEW: returned for info
    APPROVED --> BOOKED: simulated booking
    BOOKED --> DISBURSED: simulated disbursement
    SUBMITTED --> WITHDRAWN
    DECLINED --> [*]
    DISBURSED --> [*]
```
No transition leads from a recommendation straight to APPROVED/BOOKED.

## 6. Decision flow
```mermaid
sequenceDiagram
    participant O as Orchestrator
    participant A as Agents
    participant P as Policy Engine
    participant H as Human Officer
    participant B as Booking (simulated)
    participant L as Audit Log
    O->>A: run onboarding, documents, KYC, credit, income
    A->>L: AgentExecution + AuditEvent each
    O->>P: evaluate_policy(...)
    P-->>O: findings (deterministic)
    O->>A: underwriting agent drafts recommendation
    A->>L: RecommendationIssued
    O->>H: pending decision
    H->>L: ApprovalDecision (named human, reason)
    alt approved
        H->>B: authorise
        B->>L: LoanBooked / LoanDisbursed (simulated)
    end
```

## 7. Domain model
```mermaid
classDiagram
    Applicant "1" --> "*" LoanApplication
    LoanApplication --> LoanProduct
    Applicant "1" --> "1" CreditReport
    Applicant "1" --> "1" IncomeAssessment
    LoanApplication "1" --> "*" AgentExecution
    LoanApplication "1" --> "*" UnderwritingRecommendation
    UnderwritingRecommendation "1" --> "0..1" ApprovalDecision
    LoanApplication "1" --> "*" AuditEvent
    class UnderwritingRecommendation{ requires_human_decision = true }
    class ApprovalDecision{ decided_by_type = human }
    class AuditEvent{ prev_hash, event_hash }
```

## 8. Key decisions
| # | Decision | Rationale |
|---|---|---|
| ADR-1 | Pydantic v2 frozen models, `extra=forbid` | Typed, immutable, strict at boundaries |
| ADR-2 | `Decimal` + ROUND_HALF_UP; reject float/bool/NaN | Exact, auditable money; no silent coercion |
| ADR-3 | Schedule is the source of truth; last instalment absorbs rounding; total = sum(schedule) | Closing balance exactly 0 and internal consistency |
| ADR-4 | Support reducing-balance and flat rate | Both common in UAE retail quotes |
| ADR-5 | Policy/products in TOML with string decimals | Configurable without code change; avoids float parsing |
| ADR-6 | Policy rules emit findings with HARD vs REFER severity | Separates "ineligible" from "needs human"; never "approved" |
| ADR-7 | Policy evaluation returns no approval concept | Binding decision is a human `ApprovalDecision` only |
| ADR-8 | Hash-chained audit events | Tamper-evident (not tamper-proof) trail |
| ADR-9 | Synthetic IDs `SYN-nnnnnn`, fictional names, seeded generator | No real PII; reproducible fixtures |
| ADR-10 | `tzdata` dependency | `Asia/Dubai` zone data on Windows |
| ADR-11 | Only pydantic and tzdata at runtime in Phase 1 | Add FastAPI/LangGraph/Streamlit when used |
| ADR-12 | Age at maturity uses calendar months with day clamping | Deterministic, boundary-tested |

## 9. Simulated vs real
Bureau, KYC, core banking and document sources are **simulated adapters** behind interfaces and are
labelled as such in data (`SIMULATED_BUREAU`) and UI. No network calls to real institutions.
