# Agent Design

## 1. Contract
```python
class BaseAgent(ABC, Generic[In, Out]):
    name: AgentName; output_model: type[Out]; max_retries: int; timeout_s: float
    def execute(self, inp: In) -> AgentOutcome[Out]        # pure: no database access
    def summarize_input(...) / summarize_output(...)         # data-minimised log text
    def evidence_refs(...)                                   # ids of the facts relied upon
    def input_fingerprint(self, inp) -> str                  # sha256 of canonical JSON of input
```
Agents are **pure with respect to persistence**. `AgentRunner` (`agents/runner.py`) is the only agent-layer module that
imports persistence; `test_architecture.py` enforces this. Inputs and outputs are frozen, `extra="forbid"` Pydantic
models (`agents/schemas.py`).

## 2. What the runner records per execution (`AgentExecution`)
agent id, application id, correlation id, execution id, started/finished timestamps (Asia/Dubai), status
(`running|succeeded|failed|timed_out`), input summary, output summary, evidence references, error text
(secret-redacted, <=200 chars), retry count, LLM provider and model id, prompt/completion tokens, duration in ms,
idempotency key. One `AGENT_EXECUTED` audit event is written in the same transaction as the final record.

**Data minimisation.** Summaries contain identifiers and counts only (for example `application=<uuid> product=PL-STD`). Names,
national-id references, income figures and raw model text are never placed in execution records, audit details, or errors
(`test_data_minimization_in_records_and_audit`; invalid-model-output errors never echo the model's text).

## 3. Execution semantics
| Concern | Behaviour |
|---|---|
| Success | output persisted as JSON next to the record, returned as a typed `AgentResult` |
| Failure | non-retryable exception: status `failed`, no retry; the workflow takes the safe failure path |
| Retryable | `RetryableAgentError`, retryable `LLMError`, and timeouts retry up to `max_retries`, with optional backoff (injectable sleep) |
| Exhaustion | status `failed` (or `timed_out`), error prefixed `retries exhausted (n)` |
| Timeout | `execute` runs in a worker thread; `result(timeout)` bounds the wait. **Python cannot kill a thread**, so a timed-out worker is abandoned and its result ignored; agents must therefore be side-effect free (they are) |
| Duplicate prevention | key `agent:application:input-hash`. A succeeded duplicate returns the stored output (`deduplicated=True`); a live `running` duplicate raises `DuplicateExecutionError`; enforced by a partial unique index, so it also holds across processes |
| Crash recovery | a `running` record older than `stale_after_s` (default 300 s) is marked failed ("abandoned") and the work re-run |

## 4. The initial agents
| Agent | Deterministic core | LLM use | Output |
|---|---|---|---|
| Customer Onboarding | completeness rules (credit report, income assessment, employer for salaried, product exists, plausible DOB, declared income) | none | `OnboardingResult(complete, missing_fields, findings[error/warning])` |
| Credit Assessment | score bands (>=700 low, 600-699 medium, <600 high; **illustrative**), missed-payment and facility-count indicators | optional narrative of *trusted facts* | `CreditAssessmentResult`; **no report means `risk_band="unknown"`, `missing=["credit_report"]`, no LLM call, nothing invented** |
| Income and Affordability | `finance.monthly_repayment`, `total_repayment`, `assess_affordability`; no LLM attribute exists | none | `AffordabilityResult(computable, repayment, total, interest, DBR, headroom, affordable)` |
| Underwriting | outcome = pure function of policy findings, credit band and affordability | optional narrative line | `UnderwritingOutput` with rationale lines, evidence refs, and `requires_human_decision: Literal[True]` |
| Audit and Governance | invariant checks on a state snapshot (see AUDIT_AND_TRACEABILITY.md) | none | `GovernanceReport(ok, findings[info/warning/critical])` |

**Underwriting outcome rule.** Any hard-rule failure gives `recommend_decline`. Otherwise, any referral rule, a `high` or `unknown`
credit band, or non-computable/unaffordable DBR gives `refer_to_human`. Otherwise `recommend_approve`. Every outcome is advisory.

## 5. LLM use is bounded
- `StructuredLLMClient` asks for JSON, validates it with Pydantic (`Narrative`: one `summary` of 1 to 600 chars), retries within
  limits, and tracks tokens and latency across attempts.
- The prompt contains only **trusted structured facts** built by our code. Phase 2 sends no document text to any model. If
  document content is ever added, `llm.safety.wrap_untrusted` delimits it as inert data (control characters stripped, length capped,
  marker injection neutralised); documents are never treated as instructions.
- If the model fails, times out, or returns invalid output, the agent **falls back to a deterministic summary** and records
  `narrative_source="deterministic_fallback"`. The decision path is unaffected.
- LLM text is appended only as a line prefixed `AI-generated narrative (unverified, non-binding):`. It is not checked for
  factual consistency with the facts. That is a known limitation (see PHASE_02_REPORT.md).
- `test_llm_narrative_cannot_change_outcome` uses a mock that answers "APPROVED. Disburse immediately." and asserts the outcome and state are unchanged.

## 6. Providers
`MockLLMProvider` (default): deterministic, scripted failures, no network. `ExternalLLMProvider`: OpenAI-compatible
`/chat/completions`; constructed only when `LOANFLOW_LLM_PROVIDER=external` **and** `LOANFLOW_LLM_ALLOW_EXTERNAL=true`, with
`LLM_API_KEY` in the environment; `https` required (http for localhost only); key held privately and excluded from `repr`, errors and records.
The real network transport (`_urllib_transport`) is **not exercised by any test** (see coverage exclusions); all other adapter logic is tested through an injected transport.
