# Integration Architecture (Phase 3)

> **Everything in this document is SIMULATED.** No adapter contacts a bank, a bureau, an identity
> provider or a screening service. None implements an official API (not AECB, not any national
> digital-identity service, not Temenos T24). Structural tests prove the adapters cannot import a
> network library (`tests/unit/test_architecture.py::test_adapters_are_pure_and_never_touch_the_network`).

## 1. Components

| Module | Role |
|---|---|
| `integrations/base.py` | `Adapter` base class: typed request/response, scenario selection, per-attempt timeout, bounded retries with injectable backoff, retryable vs non-retryable errors, response validation, circuit breaker, timestamps and correlation id on every `Invocation`. |
| `integrations/breaker.py` | Thread-safe circuit breaker (closed, open, half-open with a single trial call). In-process state only. |
| `integrations/errors.py` | `IntegrationTimeoutError`, `IntegrationUnavailableError` (retryable); `IntegrationInvalidResponseError`, `IntegrationRejectedError`, `CircuitOpenError`, `IntegrationConfigError` (not retryable). |
| `integrations/identity.py` | Simulated digital-identity verification. |
| `integrations/screening.py` | Simulated sanctions/watch-list screening against a **synthetic** list label only. |
| `integrations/bureau.py` | Simulated AECB-*style* credit bureau (illustrative score, obligations, delinquency, enquiries). |
| `integrations/income.py` | Simulated employer/salary verification. |
| `integrations/core_banking.py` | Simulated core-banking lookups + schedule preview; `BookingGateway` future interface whose only implementation raises. |
| `integrations/gateway.py` | The only persistence-aware piece: idempotency, duplicate prevention, sanitized audit, parallel fan-out. |
| `integrations/suite.py` | Builds the adapters; any mode other than `simulation` raises `IntegrationConfigError`. |
| `integrations/redaction.py` | Redacts sensitive keys, `SYN-` references and secrets before anything is logged. |
| `orchestration/verification.py` | Maps adapter responses onto domain models (`CreditReport`, `IncomeAssessment`) and builds requests. |

Adapters are **pure** (no database). The gateway runs adapter work in worker threads only for the
pure simulation call; every database write happens afterwards on the calling thread, in input order.

## 2. Request lifecycle

1. The workflow asks the gateway for an adapter call. The idempotency key is
   `adapter : application_id : sha256(canonical request without correlation id)`.
2. A previously **succeeded** call with that key is returned from storage (`from_cache=True`); the
   service is not contacted. Failed calls are recorded but never cached, so a later retry really retries.
3. Otherwise the adapter runs: breaker check, then up to `1 + max_retries` attempts, each bounded by
   `timeout_s`. A timeout or unavailable answer is retried; an invalid payload is not.
4. The raw payload is validated against the Pydantic response model. A failure is reported as
   `IntegrationInvalidResponseError`; the payload is **never** echoed into errors or logs.
5. In one transaction the gateway stores an `integration_calls` row (no request payload) and appends
   an `INTEGRATION_CALLED` audit event containing only ids, status, attempts, latency, scenario, error
   class and an allow-listed set of response fields (`audit_fields` per adapter).
6. The returned `IntegrationOutcome.provenance` (`integration:<adapter>:<call_id>`) is attached to the
   `evidence_refs` of every agent execution that consumed the data.

A unique partial index (`uq_integration_success_key`) means two concurrent identical successes
cannot both be stored; the loser re-reads the winner.

## 3. Workflow

```mermaid
flowchart LR
  S[Submission<br/>duplicate check] --> O[Onboarding]
  O --> D[Document Validation<br/>Document Intelligence Agent]
  D --> V[Verification fan-out<br/>identity / screening / bureau / income<br/>in parallel]
  V --> K[KYC and Compliance Agent]
  K -->|continue| C[Credit Assessment<br/>bureau evidence]
  C --> A[Affordability<br/>verified income + finance engine]
  A --> P[Policy evaluation]
  P --> U[Underwriting recommendation]
  U --> H[Human review queue]
  O -->|incomplete| M[RETURNED_FOR_INFORMATION]
  D -->|missing / injection / inconsistent| M
  K -->|manual| M
  K -->|block| X[POLICY_INELIGIBLE]
  K -->|retry / unresolved| F[FAILED safe path<br/>resumable]
  C -->|bureau failure| F
  A -->|income unverified/mismatch| M
  P -->|hard failure| X
```

Notes:
* The four verification calls are independent and run in parallel (`call_many`). `kyc` and
  `verification` are deliberately **not** skippable on resume: a failed integration must be retried.
  Both are idempotent (gateway cache + agent-runner idempotency), so re-running is cheap.
* Without `Services.integrations` the Phase 2 graph is built unchanged (the new nodes are not added).
* The graph never approves, books or disburses; its furthest move is `PENDING_HUMAN_REVIEW`.

## 4. Sequence diagrams

### 4.1 Happy path (all four checks succeed)

```mermaid
sequenceDiagram
  participant W as Workflow
  participant G as IntegrationGateway
  participant I as Identity (SIMULATED)
  participant S as Screening (SIMULATED)
  participant B as Bureau (SIMULATED)
  participant E as Employer (SIMULATED)
  participant DB as SQLite + audit chain
  W->>G: call_many(identity, screening, bureau, income)
  G->>DB: lookup succeeded calls by idempotency key (none)
  par parallel, pure simulation
    G->>I: invoke
    G->>S: invoke
    G->>B: invoke
    G->>E: invoke
  end
  I-->>G: status=verified
  S-->>G: status=clear
  B-->>G: score, obligations (validated)
  E-->>G: status=verified, income
  loop for each outcome, in order, calling thread
    G->>DB: integration_calls row + INTEGRATION_CALLED audit event
  end
  G-->>W: outcomes with provenance refs
  W->>W: KYC agent -> continue; credit; affordability; policy; underwriting
  W->>DB: PENDING_HUMAN_REVIEW (no decision recorded)
```

### 4.2 Timeout, retry, circuit breaker, safe failure and resume

```mermaid
sequenceDiagram
  participant W as Workflow
  participant G as Gateway
  participant B as Bureau (SIMULATED)
  participant CB as Circuit breaker
  participant DB as SQLite + audit
  W->>G: call(bureau)
  G->>CB: before_call()
  CB-->>G: closed
  G->>B: attempt 1
  B--xG: timeout (retryable)
  G->>B: attempt 2
  B--xG: unavailable (retryable)
  G->>CB: record_failure()
  G->>DB: failed call + audit (error class, attempts=2)
  G-->>W: outcome ok=False
  W->>DB: StepFailedError -> FAILED (note: bureau unresolved), checkpoint kept
  Note over W,DB: Never treated as verified. Underwriting is never reached.
  W->>G: re-run after service recovers
  G->>DB: failed calls are not cached
  G->>B: attempt 1
  B-->>G: valid response
  G->>DB: succeeded call + audit
  W->>W: resume: onboarding/documents skipped, verification re-runs, rest proceeds
  Note over CB: After N consecutive failures the breaker opens; calls fail fast with CircuitOpenError (attempts=0) until the reset window, then one half-open trial.
```

### 4.3 Compliance referral (potential match)

```mermaid
sequenceDiagram
  participant W as Workflow
  participant S as Screening (SIMULATED)
  participant K as KYC and Compliance Agent
  participant L as LifecycleService
  participant H as Human reviewer
  W->>S: screen subject
  S-->>W: status=potential_match (synthetic list)
  W->>K: identity=verified, screening=potential_match
  K-->>W: route=manual, verified=False, requires_human_review=True
  W->>L: transition -> RETURNED_FOR_INFORMATION (note: SCREENING_POTENTIAL_MATCH)
  Note over W,L: No credit assessment, no recommendation is produced.
  H->>H: out-of-band review (no workflow state exists for it yet; see limitations)
```

## 5. Core banking

`SimulatedCoreBanking` offers customer lookup/validation, product eligibility, a structural loan
account check (always `valid=False`: nothing can be booked) and a non-binding schedule preview
computed by `loanflow.finance`. `BookingGateway` is an abstract future interface;
`DisabledBookingGateway` raises `BookingNotAvailableError`. A test walks the whole source tree and
fails if any module defines a working `book_loan`/`disburse`. There is no `BOOKED`/`DISBURSED` state.

## 6. Limitations

* The circuit breaker is per process and in memory; multiple workers do not share state.
* Timeouts abandon a worker thread (Python cannot kill it); safe only because adapters are pure.
* "Parallel" means threads inside one process; real network adapters would need async or process pools.
* Compliance referrals reuse `RETURNED_FOR_INFORMATION`; there is no dedicated compliance-review
  state (changing the lifecycle requires editing `domain/lifecycle.py` and its exhaustive test).
* Simulated services return perfect structure on demand; real services would differ in latency,
  partial failures, schema drift and rate limits. No performance figure is claimed.
