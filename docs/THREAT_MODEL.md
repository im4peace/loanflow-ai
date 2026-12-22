# Threat Model (Phase 3)

Scope: the simulated integrations, document intake, KYC/compliance routing, audit checkpoints and
dependency supply chain, layered on the Phase 2 approval boundary. This is a design-level review of
a **demo**, not a certification. Authentication is demo-grade (out of scope for Phase 3).

## 1. Assets and trust boundaries

Assets: integrity of credit outcomes; the human-decision boundary; audit evidence; synthetic subject
data; (hypothetical) credentials. Boundaries: (1) uploaded document -> parser; (2) simulated service
-> adapter (response validation); (3) agent -> authority (agents recommend only); (4) process ->
SQLite file; (5) SQLite file -> external checkpoint store; (6) repository -> third-party packages.

## 2. Threats, controls and evidence

| # | Threat | Control | Evidence |
|---|---|---|---|
| T1 | Prompt injection in a document tries to approve, override policy, leak secrets or impersonate a reviewer | No LLM in the document agent; documents are data; authority is structural; flagged documents are routed to a person | `test_injection_corpus_*` (6 categories), `test_injection_documents_never_change_outcome_rules`, scenario 8 |
| T2 | Malicious PDF (bomb, active content, malformed, huge) | Size/page/text/decompression limits; active-content refusal; strict structure checks | `test_documents.py` (bomb, JS/Launch/Encrypt/URI, truncation, bad stream) |
| T3 | Path traversal or reserved names via filename | Filename reduced to a label; storage by id/hash | `test_safe_filename`, `test_unsafe_filenames_rejected` |
| T4 | Integration returns malformed/contradictory data | Pydantic validation, no retry, payload not echoed; bureau consistency check; inconsistent data not used | `test_invalid_response_*`, `inconsistent_data` routing test |
| T5 | Unresolved KYC/compliance treated as pass | `verified` only when identity verified AND screening clear; unresolved -> retry/failure path; never reaches underwriting | `test_kyc_matrix`, `test_unresolved_screening_is_never_treated_as_verified` |
| T6 | Unverified or mismatched income silently accepted | Only `status=verified` becomes an `IncomeAssessment`; affordability refuses otherwise | `test_affordability_refuses_unverified_income`, scenario 6 |
| T7 | Agent or system identity makes a decision / books a loan | `require_human`; no booking implementation; structural source scan; no BOOKED state | `test_agents_and_systems_cannot_decide_and_booking_does_not_exist`, `test_no_booking_or_disbursement_implementation_exists` |
| T8 | Stale recommendation approved after data change | Fingerprint-bound decisions; amendments reopen the case | `test_amendment_after_verification_makes_the_recommendation_stale` |
| T9 | Duplicate submission / replay causes double processing | Dedupe key inside a `BEGIN IMMEDIATE` transaction; idempotent gateway; runner idempotency | scenario 9, multi-process `test_concurrent_identical_submissions_create_exactly_one_application` |
| T10 | Cascading dependency outage | Retry bounds, timeouts, circuit breaker, safe-failure path, resumable | breaker and failure-routing tests, scenario 7 |
| T11 | Audit log edited, reordered or truncated | Hash chain + DB triggers; signed external checkpoints; `audit_cli verify` | `test_audit_checkpoints.py`, multi-process chain test |
| T12 | PII or secrets leak into logs/audit | Allow-listed audit fields; no request payloads stored; redaction helper; secret scanner in tests and CI | `test_gateway_records_and_audits_without_sensitive_data`, `test_no_secrets.py` |
| T13 | Live API / telemetry call by accident | Adapters cannot import network libs (AST test); non-simulation mode rejected; tracing env forced off; CI also sets it off | architecture tests, `test_suite_defaults_to_simulation_only` |
| T14 | Vulnerable or malicious dependency | Hash-verified lock files, `pip-audit`, Dependabot, minimal runtime set | `test_dependency_governance.py`; local `pip-audit`: no known vulnerabilities in the locked set (2026-12-22) |
| T15 | Concurrent writers corrupt the chain | Serialised append (`BEGIN IMMEDIATE`), busy timeout, unique sequence | 4-process x 25-append test: contiguous sequence 1..100, chain valid |

## 3. Why external checkpoints are NOT a real independent trust boundary

The checkpoint publisher writes a signed, chained record to a **separate directory on the same
machine** and the HMAC key comes from the same environment. That is enough to detect accidents,
bugs and an attacker who can modify only the database file: tail truncation and a consistent
rewrite both fail verification (tested). It does **not** protect against a hostile machine
administrator or anyone with the process's privileges:

* they can read the key, forge checkpoints, rewrite the database and the checkpoint file together;
* they can delete the checkpoint file entirely (verification then reports "0 checkpoints", which is
  indistinguishable from "none ever published" unless an operator tracks the expected count);
* they can drop the append-only triggers (the tests do exactly that to simulate the attacker).

Real independence needs the anchor held by a different party/trust domain: a WORM/object-lock bucket
or a transparency log written by a separate service account, with the signing key in an HSM/KMS the
application host cannot export, plus an alert if checkpoints stop arriving. Treat the audit log as
**tamper-evident under limited attacker capability**, never tamper-proof.

## 4. Accepted residual risks

* Demo-grade authentication; no real in-process privilege boundary between agents and services.
* Heuristic injection detection can be bypassed (defence is structural, not detection).
* The hand-written PDF parser is small but is still security-sensitive code with a limited fuzzing history (none beyond the unit tests).
* `langsmith`/`httpx`/`requests` are installed transitively by `langgraph`; tracing is forced off but the code is present.
* The circuit breaker and duplicate cache are per-process / per-database respectively.
* No rate limiting, no input quota per user, no malware scanning of uploads.
* Fairness/bias of illustrative policy and bureau bands is unreviewed.

## Phase 5 additions
| Threat | Control | Residual |
|---|---|---|
| Silent bypass of a failed AI gate | no override flag; exceptions need a different risk reviewer; run stays FAIL | demo policy, not enterprise change control |
| Unapproved data sent to a model provider | env enable + key + cost cap + interactive typed confirmation; allow-listed prompt | a human can approve a run |
| Fabricated or inflated results | results only from stored runs; digest reproducibility; "Not evaluated" | local DB can be edited by the host owner |
| Injection via documents/fields | untrusted text never reaches a model; regex flagging | detection gaps measured (KL-05) |
| Container exposure | host-loopback publish, non-root, read-only, no creds | untested build; Streamlit binds 0.0.0.0 inside |
