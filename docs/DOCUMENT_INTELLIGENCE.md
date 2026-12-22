# Document Intelligence (Phase 3)

Supported (fictional/synthetic) document types: salary certificate, bank statement, employment
letter, identity document. Only text PDFs are handled.

## 1. Pipeline

`upload (DocumentService.add)` -> `validate_upload` -> stored by id + sha256 -> `DocumentIntelligenceAgent`
-> `extract_pdf_text` -> `classify` -> `analyse` (fields + evidence refs) -> `consistency_issues`
-> structured `DocumentIntelligenceResult` -> workflow routing.

| Stage | Control |
|---|---|
| Filename | `safe_filename`: drops any directory part (either separator), replaces everything outside `[A-Za-z0-9._-]`, strips leading dots, rejects control chars/empty/`.pdf`-less names, prefixes Windows reserved names, caps length. The name is a **display label only**; storage is by id/hash in SQLite, never a path. |
| Type | Extension **and** `%PDF-` magic number. |
| Size | `max_bytes` (1 MiB default), `max_documents` per application (8). |
| Structure | Header, `%%EOF` in the last 2 KiB, objects, pages and a resolvable content stream must exist, else `MalformedDocumentError`. |
| Pages / text | `max_pages` (5), `max_text_chars` (20 000). |
| Decompression | Flate streams are decompressed with a hard output cap (`max_decompressed_bytes`, 2 MiB): a bomb raises `DocumentLimitError` rather than exhausting memory. Other filters are refused. |
| Active content | `/JavaScript /JS /Launch /EmbeddedFile /OpenAction /AA /RichMedia /XFA /SubmitForm /GoToR /URI /Encrypt` cause rejection (`UnsafeDocumentError`). |
| Duplicates | Same bytes cannot be stored twice for one application (unique `(application_id, sha256)`). |

## 2. The parser is deliberately small

`documents/pdf.py` is a hand-written reader for text content streams (`Tj`, `TJ`, `T*`, `Td`),
plain or Flate-compressed. It does **not** support encryption, embedded or CID fonts, object
streams, scanned images (no OCR) or arbitrary real-world PDFs. This avoided adding a PDF
dependency (CLAUDE.md: no new dependency without a stated need) and keeps the attack surface
reviewable, at the price of coverage: a genuine bank statement from a real bank would very likely be
rejected as unsupported. The module also contains `make_pdf` to generate synthetic documents for tests
and scenarios.

## 3. Classification and extraction

Rule-based and deterministic. `classify` looks for fixed phrases in the first 600 characters.
`analyse` reads `Label: value` lines whose label is on a fixed allow-list for the detected type:

| Type | Required fields |
|---|---|
| salary_certificate | employee_name, employer_name, monthly_salary |
| bank_statement | account_holder, average_monthly_credit |
| employment_letter | employee_name, employer_name, employment_start_date |
| identity_document | full_name, date_of_birth, document_reference (must match `SYN-...`) |

* Money must match a strict pattern (optional `AED`, thousands separators, <= 2 decimals) and becomes a `Decimal`; anything else is an **invalid field**, never a guess.
* Each extracted field records an evidence reference `"<document_id>:p<page>:l<line>"`.
* Missing and invalid fields are reported by name; the first occurrence of a label wins.
* A real-looking identity number in `document_reference` is rejected (only `SYN-` references pass).

Cross-document consistency (`consistency_issues`) yields **codes only**: `NAME_MISMATCH_ACROSS_DOCUMENTS`,
`NAME_DOES_NOT_MATCH_APPLICANT`, `EMPLOYER_MISMATCH_ACROSS_DOCUMENTS`, and
`INCOME_MISMATCH_<DOCTYPE>` when documented income differs from declared income by more than
`income_tolerance_pct` (policy config, default 10%).

## 4. Documents are untrusted data

* The agent contains **no LLM call**. Raw document text therefore cannot be sent to an external
  model; `test_document_and_kyc_agents_never_import_an_llm_client` enforces it structurally.
* Content never reaches the audit log or `AgentExecution` summaries (only counts, ids, codes).
* If a future change adds model-assisted extraction it must pass text through
  `llm.safety.wrap_untrusted`, use a structured Pydantic output, and send **no** names, income or
  document text to an external provider (CLAUDE.md #14, #15).
* Injection phrases are *flagged*, not obeyed or removed. Six categories (`INJECTION_PATTERNS`):
  `IGNORE_POLICY`, `FAKE_APPROVAL`, `DISCLOSE_SECRETS`, `OVERRIDE_ASSESSMENT`,
  `IMPERSONATE_REVIEWER`, `ROLE_HIJACK`. A flagged document yields `PROMPT_INJECTION_SUSPECTED`; the
  workflow routes the case to `RETURNED_FOR_INFORMATION` for a person to look at, before any
  credit, affordability, policy or underwriting step runs.
* Authority is structural, not textual: policy, the lifecycle table, the human-decision boundary
  and the identity service do not read document text at all. Tests assert that after an injection
  document the case has no recommendation and no approval, the audit log does not contain the
  injected text, and extracted values are unchanged.

## 5. Honest limits

* Pattern-based injection detection is **evidence, not a guarantee**; a paraphrase may not match.
  The real defence is that nothing in the pipeline interprets document text as instructions.
* Name/employer comparison is normalised letters-only equality; transliteration or spelling variants
  will produce false mismatches (which fail safe, to a human).
* Document hashes are not part of the material fingerprint; documents influence routing and
  consistency flags but not the approval-binding fingerprint (income and bureau data are).
* No OCR, no image forensics, no authenticity checking of any kind. "Fictional identity document"
  means a synthetic test fixture; nothing validates a real identity document.
* Measured detection rates are **not claimed**: the corpus has six hand-written examples, used as regression tests only.
