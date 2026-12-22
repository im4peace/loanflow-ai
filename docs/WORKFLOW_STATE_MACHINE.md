# Workflow and Application State Machine

Source of truth: `src/loanflow/domain/lifecycle.py` (pure, no I/O). Enforced at runtime by
`workflow/lifecycle_service.py`; exhaustively tested in `tests/unit/test_lifecycle.py`, which checks
**every one of the 11 x 11 state pairs**: defined transitions are legal for some actor, all others raise
`InvalidTransitionError` for every actor type.

## 1. Application lifecycle
```mermaid
stateDiagram-v2
    [*] --> DRAFT
    DRAFT --> SUBMITTED
    SUBMITTED --> VALIDATING
    VALIDATING --> ASSESSMENT_IN_PROGRESS
    VALIDATING --> RETURNED_FOR_INFORMATION
    VALIDATING --> FAILED
    ASSESSMENT_IN_PROGRESS --> POLICY_INELIGIBLE
    ASSESSMENT_IN_PROGRESS --> PENDING_UNDERWRITING
    ASSESSMENT_IN_PROGRESS --> RETURNED_FOR_INFORMATION
    ASSESSMENT_IN_PROGRESS --> FAILED
    PENDING_UNDERWRITING --> PENDING_HUMAN_REVIEW
    PENDING_UNDERWRITING --> FAILED
    PENDING_HUMAN_REVIEW --> APPROVED
    PENDING_HUMAN_REVIEW --> REJECTED
    PENDING_HUMAN_REVIEW --> RETURNED_FOR_INFORMATION
    PENDING_HUMAN_REVIEW --> VALIDATING
    PENDING_UNDERWRITING --> VALIDATING
    ASSESSMENT_IN_PROGRESS --> VALIDATING
    POLICY_INELIGIBLE --> REJECTED
    POLICY_INELIGIBLE --> RETURNED_FOR_INFORMATION
    RETURNED_FOR_INFORMATION --> SUBMITTED
    FAILED --> SUBMITTED
    APPROVED --> [*]
    REJECTED --> [*]
```
21 legal transitions. `APPROVED` and `REJECTED` are terminal. There is **no** `BOOKED`/`DISBURSED` state:
booking is out of scope for Phase 2.

## 2. Transition table and authorization
| From | To | Permitted actor types |
|---|---|---|
| DRAFT | SUBMITTED | human/system |
| SUBMITTED | VALIDATING | agent/system |
| VALIDATING | ASSESSMENT_IN_PROGRESS | agent/system |
| VALIDATING | RETURNED_FOR_INFORMATION | agent/system |
| VALIDATING | FAILED | agent/system |
| ASSESSMENT_IN_PROGRESS | POLICY_INELIGIBLE | system |
| ASSESSMENT_IN_PROGRESS | PENDING_UNDERWRITING | system |
| ASSESSMENT_IN_PROGRESS | RETURNED_FOR_INFORMATION | agent/system |
| ASSESSMENT_IN_PROGRESS | FAILED | agent/system |
| PENDING_UNDERWRITING | PENDING_HUMAN_REVIEW | agent/system |
| PENDING_UNDERWRITING | FAILED | agent/system |
| PENDING_HUMAN_REVIEW | APPROVED | human (decision, approval service only) |
| PENDING_HUMAN_REVIEW | REJECTED | human (decision, approval service only) |
| PENDING_HUMAN_REVIEW | RETURNED_FOR_INFORMATION | human (decision, approval service only) |
| PENDING_HUMAN_REVIEW | VALIDATING | system |
| PENDING_UNDERWRITING | VALIDATING | system |
| ASSESSMENT_IN_PROGRESS | VALIDATING | system |
| POLICY_INELIGIBLE | REJECTED | human |
| POLICY_INELIGIBLE | RETURNED_FOR_INFORMATION | human |
| RETURNED_FOR_INFORMATION | SUBMITTED | human/system |
| FAILED | SUBMITTED | system |

Rules enforced in code:
- **A recommendation never changes state.** Issuing a recommendation moves the case to
  `PENDING_HUMAN_REVIEW`, nothing further.
- **Decision transitions** (`PENDING_HUMAN_REVIEW` to `APPROVED`/`REJECTED`/`RETURNED_FOR_INFORMATION`) are
  refused by `LifecycleService.transition()` and reachable only through `ApprovalService.decide()`.
- **`POLICY_INELIGIBLE` has no edge to `PENDING_HUMAN_REVIEW` or `APPROVED`.** A hard policy failure cannot be bypassed.
- **Material change** (`CaseService.amend`) reopens `VALIDATING` from any in-flight state, and resets the workflow checkpoint, so earlier recommendations become stale.
- Every attempted violation is audited as `ACCESS_DENIED`; every success as `STATE_TRANSITION`, in the same transaction as the state change (compare-and-set on the row `version`).

## 3. Orchestration graph (generated from the compiled LangGraph)
```mermaid
graph TD;
    START([start]) --> onboarding
    onboarding -. ok .-> credit
    onboarding -. manual .-> manual_action
    onboarding -. fail .-> safe_failure
    credit -. ok .-> affordability
    credit -. manual .-> manual_action
    credit -. fail .-> safe_failure
    affordability -. ok .-> policy
    affordability -. manual .-> manual_action
    affordability -. fail .-> safe_failure
    policy -. eligible .-> underwriting
    policy -. ineligible .-> ineligible_end
    policy -. fail .-> safe_failure
    underwriting -. ok .-> human_review_queue
    underwriting -. fail .-> safe_failure
    human_review_queue --> governance
    manual_action --> governance
    ineligible_end --> governance
    safe_failure --> governance
    governance --> END([end])
```
`WorkflowEngine.mermaid()` regenerates this from the real graph; a test asserts all ten nodes exist.

| Node | State effect | Routes |
|---|---|---|
| onboarding | SUBMITTED to VALIDATING; if complete, to ASSESSMENT_IN_PROGRESS | ok / manual (missing information) / fail |
| credit | none | ok / manual (no credit data) / fail |
| affordability | none | ok / manual (not computable) / fail |
| policy | to PENDING_UNDERWRITING, or to POLICY_INELIGIBLE | eligible / ineligible / fail |
| underwriting | stores recommendation, to PENDING_HUMAN_REVIEW | ok / fail |
| human_review_queue | none (queue marker + audit) | governance |
| manual_action | to RETURNED_FOR_INFORMATION | governance |
| ineligible_end | none | governance |
| safe_failure | to FAILED | governance |
| governance | none (read-only checks) | END |

## 4. Checkpoints, resume and idempotency
- After each of onboarding, credit, affordability, policy and underwriting succeeds, the engine saves a
  `WorkflowCheckpoint` (`completed` steps and the `route` each took) with optimistic concurrency.
- `WorkflowEngine.run()` is both *start* and *resume*: completed steps are skipped and their stored route replayed.
  A fresh engine instance after a crash continues from the first incomplete step (tested at five crash points).
- Agent steps are idempotent through the runner's key `agent:application:sha256(input)`: a completed
  execution is returned from the database instead of re-run. The underwriting step also detects "recommendation
  already stored for this fingerprint" so a crash between commit and checkpoint cannot issue a duplicate.
- `FAILED` cases are retried by calling `run()` again (`FAILED to SUBMITTED`); successful steps are not repeated.
- Retries: agents declare `max_retries` (transient errors and timeouts only). Programming errors are not retried.

## 5. Failure behaviour
Any exception in a node (agent failure, timeout, retry exhaustion, bug) is caught, recorded in the
checkpoint with secrets redacted, and routed to `safe_failure`, which sets `FAILED`. It never advances
the case. `governance` still runs, so the failure is visible in the audit trail.

## Phase 3 additions (no lifecycle change)
The 11 states and 21 transitions are unchanged. New workflow stages map onto existing states:

| Outcome | Final state | Notes |
|---|---|---|
| Missing/unusable documents, injection flagged, document inconsistency | `RETURNED_FOR_INFORMATION` | uploading a missing document reopens the case (`SUBMITTED`) and resets the checkpoint |
| Identity mismatch/expired/missing, screening potential match / insufficient information | `RETURNED_FOR_INFORMATION` | reuses the existing state; a dedicated compliance-review state is a backlog item |
| Simulated confirmed screening block | `POLICY_INELIGIBLE` | no path to review or approval |
| Integration timeout / unavailable / invalid / circuit open | `FAILED` | resumable: `FAILED -> SUBMITTED` on re-run; failed calls are retried |
| Bureau inconsistent, income unverified or mismatched | `RETURNED_FOR_INFORMATION` | |
| Everything verified, policy passes | `PENDING_HUMAN_REVIEW` | only a named human can move it further |

