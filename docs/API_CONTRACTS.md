# Integration API Contracts (SIMULATED)

These are the **internal, illustrative** contracts between LoanFlow AI and its simulated services.
They are not the contracts of any real provider. All subjects are synthetic (`SYN-nnnnnn`). The
examples below were produced by running the adapters (frozen clock 2026-01-15 10:00 +04:00).

## 1. Common envelope

Every request extends `IntegrationRequest`: `correlation_id` (1-64 chars) and `applicant_ref`
(`^SYN-\d{6}$`; real-looking identifiers are rejected by validation). The correlation id is **not**
part of the idempotency key. Every call yields an `Invocation`:

```json
{"adapter": "identity_verification", "correlation_id": "corr-001",
 "error_class": "IntegrationUnavailableError", "retryable": true, "attempts": 2,
 "scenario": "service_unavailable", "response": null,
 "started_at": "...", "finished_at": "...", "latency_ms": 0}
```

Responses carry a `service` label (`SIMULATED_*`), a synthetic reference (`SYN-IDV-...`,
`SYN-SCR-...`, `SYN-BUR-...`, `SYN-INC-...`) and a timezone-aware timestamp.

## 2. Scenarios per adapter

| Adapter | Scenarios (default first) |
|---|---|
| `identity_verification` | `identity_verified`, `identity_mismatch`, `expired_identity`, `missing_information`, `service_unavailable`, `timeout`, `invalid_response` |
| `sanctions_screening` | `clear`, `potential_match`, `confirmed_block`, `insufficient_information`, `screening_unavailable`, `timeout`, `invalid_response` |
| `credit_bureau` | `standard`, `delinquent`, `inconsistent_data`, `service_unavailable`, `timeout`, `invalid_response` |
| `income_verification` | `income_verified`, `income_mismatch`, `employer_unverified`, `missing_information`, `timeout`, `service_unavailable`, `invalid_response` |

Selection: `SimulationConfig(default=..., overrides={applicant_ref: scenario})`. Unknown names raise
`IntegrationConfigError` at construction.

## 3. Identity verification

Request: `full_name`, `date_of_birth`, `nationality`.
Response `status`: `verified | mismatch | expired | missing_information`; `name_match: bool|null`;
`identity_expiry`; `verification_reference`. Audited fields: `status` only.

## 4. Sanctions / watch-list screening

Request: same fields as identity. Response `status`:
`clear | potential_match | confirmed_block | insufficient_information`, `list_version` is always
`SYNTHETIC-LIST-DEMO`; no real list is consulted.

```json
{"service":"SIMULATED_SCREENING_SERVICE","screening_reference":"SYN-SCR-A6C87467",
 "status":"potential_match","list_version":"SYNTHETIC-LIST-DEMO",
 "match_reference":"SYN-HIT-A6C87467","screened_at":"2026-01-15T10:00:00+04:00"}
```

Routing by the KYC & Compliance Agent (`agents/kyc.py`, deterministic):

| Identity | Screening | KYC | Compliance | Route |
|---|---|---|---|---|
| verified | clear | verified | clear | `continue` |
| verified | potential_match / insufficient_information | verified | needs_human_review | `manual` |
| any | confirmed_block | (as returned) | blocked | `block` |
| mismatch / expired / missing | clear | failed / needs_information | clear | `manual` |
| no usable answer | clear, or no usable answer | unresolved | clear / unresolved | `retry` (safe failure) |
| verified | no usable answer | verified | unresolved | `retry` (safe failure) |
| a definitive negative on one check | no usable answer on the other | (as returned) | (as returned) | `manual` |

`verified` is true **only** for identity=verified AND screening=clear. A definitive negative answer
takes precedence over an unresolved one; an unresolved check is never success.

## 5. Credit bureau (AECB-style, synthetic)

**Not an official AECB API and not a real scoring model.** The response embeds that disclaimer.

```json
{"service":"SIMULATED_CREDIT_BUREAU",
 "disclaimer":"SYNTHETIC DATA: not an official AECB API and not a real scoring model",
 "bureau_reference":"SYN-BUR-A6C87467","credit_score":720,
 "obligations":[{"product_type":"personal_loan","outstanding_balance":"20000.00","monthly_repayment":"1000.00"}],
 "total_outstanding_balance":"20000.00","total_monthly_repayment":"1000.00",
 "missed_payments_12m":0,"max_days_past_due":0,"enquiries_6m":1,
 "generated_at":"2026-01-15T10:00:00+04:00"}
```

Money is a `Decimal` string. `consistency_issues()` flags internal contradictions
(`TOTAL_BALANCE_MISMATCH`, `TOTAL_REPAYMENT_MISMATCH`, `DELINQUENCY_WITHOUT_MISSED_PAYMENTS`,
`MISSED_PAYMENTS_WITHOUT_DELINQUENCY`). An inconsistent report is **not used**: the Credit Agent
reports `data_available=false` with `bureau_data_inconsistent:<code>` and the case is returned.
Mapping to the domain `CreditReport`: `existing_monthly_obligations = total_monthly_repayment`,
`active_facilities = len(obligations)`.

## 6. Employer / salary verification

Request: `employer_name`, `declared_monthly_income` (Decimal). Response `status`
`verified | mismatch | missing_information`, `employer_status` `verified | unverified | not_found`.

```json
{"service":"SIMULATED_EMPLOYER_VERIFICATION","verification_reference":"SYN-INC-A6C87467",
 "status":"mismatch","employer_status":"verified","verified_monthly_income":"12000.00",
 "employment_months":36,"checked_at":"2026-01-15T10:00:00+04:00"}
```

Only `status=verified` becomes an `IncomeAssessment` (`method="employer_verified"`;
`income_stable` when employer verified and tenure >= `min_stable_employment_months` from policy
config). Mismatch/missing yields **no** assessment; the Affordability Agent returns
`computable=false, reason=income_mismatch|income_unverified`.

## 7. Document intelligence (agent contract)

`DocumentIntelligenceInput`: `documents[{document_id, filename, content_b64}]`, `required_types`,
`applicant_name`, `declared_income`, `income_tolerance`. `DocumentIntelligenceResult`: `complete`,
per-document summaries (field names found/missing/invalid, injection flags, evidence refs),
`missing_document_types`, `consistency_issues`, `injection_detected`, `documented_income`,
`issue_codes`. Raw bytes are never logged or audited (`content_b64` is excluded from `repr`).

## 8. Core banking (illustrative)

| Operation | Returns |
|---|---|
| `lookup_customer(national_id_ref)` | `CustomerRecord | None` |
| `validate_customer(customer_ref, expected_name)` | `(bool, reasons)` |
| `product_eligibility(product_id, amount, tenor)` | `ProductEligibility` |
| `validate_loan_account(ref)` | `LoanAccountValidation` (never valid) |
| `preview_schedule(product_id, amount, tenor)` | `SchedulePreview(binding=False)` |
| `BookingGateway.book_loan / disburse` | **raise `BookingNotAvailableError`** |

## 9. Error contract

| Error | Retryable | Meaning |
|---|---|---|
| `IntegrationTimeoutError` | yes | no answer within `timeout_s` |
| `IntegrationUnavailableError` | yes | service reports unavailable |
| `IntegrationInvalidResponseError` | no | payload failed schema validation (payload not echoed) |
| `IntegrationRejectedError` | no | request refused |
| `CircuitOpenError` | no | breaker open; service not contacted (`attempts=0`) |
| `IntegrationConfigError` | no | unknown scenario, bad settings or non-simulation mode |
