# Phase 4 report — secure API, authenticated review and dashboards

All numbers below come from commands run in this repository; commands and dates are in the Git history. Nothing was pushed; the
GitHub Actions workflow has **never run remotely**.

## 1. Executive summary
Phase 4 adds a versioned FastAPI service, Argon2id/session authentication with five roles, application-level access control, a Streamlit
dashboard that uses only the REST API, executive metrics computed from stored records, an agent control tower, an underwriting
workbench with server-verified reviewer identity, integration monitoring with controlled failure scenarios, an audit console and a
localhost demo launcher. The 609 Phase-3 tests were preserved and still pass (the suite is now 719). Domain, orchestration and
governance controls are unchanged; the only edits to Phase-2/3 code are the new roles, `IdentityService.issue_from_authenticated`, and
the rule that only `APPROVER_ROLES` may record APPROVED.

## 2. Implemented API endpoints
See `docs/API_REFERENCE.md` (28 paths under `/api/v1`): auth, users, applications (create/list/get/timeline), documents (+ synthetic
generator), workflow (status/run), assessment, recommendations, decisions, agent executions, integrations (status/calls/scenario),
audit (events/verify/checkpoint/export), dashboard metrics, products/calculator/applicants, demo scenarios, health.

## 3. Dashboard pages
Executive dashboard · Loan application · Application pipeline (+case detail) · Agent control tower · Underwriting workbench ·
Integration monitoring · Audit & governance · Demo mode · Sign-in. Screenshots: `docs/screenshots/` (captured from the running app).

## 4. Authentication and RBAC controls
Argon2id; opaque 256-bit tokens stored as SHA-256; absolute expiry; logout/deactivation revocation; DB-backed login throttling (5/5 min,
per user and per client); hashed audit subjects; generic errors and timing equalisation; server-side capability checks per route;
ownership checks (404); decision identity from the session only; administrator has no decision capability; risk reviewer cannot approve.
Details and limits: `docs/AUTHENTICATION_AND_RBAC.md`.

## 5. Actual test results
`pytest -q --cov=loanflow` in the project venv (Python 3.14): **719 passed**. Split: 614 unit, 57 API, 46 UI, 2 multi-process integration.
Clean-environment check (fresh clone, fresh Python 3.12.16 venv, hash-verified `requirements-dev.lock`, editable install): **719 passed**;
`ruff check` clean; `run_scenarios.py` 10/10 scenarios matched; `scan_secrets.py` found nothing; demo-user setup succeeded.
API coverage of the required areas: all ten scenarios (parametrised) through the API, role violations, credential forgery, replay after
logout, expiry, deactivation, rate limiting, cross-application access, unauthorised/administrator/risk-reviewer approval, stale
recommendation (version and fingerprint), invalid workflow state, document-upload attacks (traversal name, wrong type, fake PDF,
oversize, duplicate content), validation/error model, idempotency, pagination/filter/LIKE-escape, tamper detection through `/audit/verify`.
Not tested: concurrency under load, browser-level behaviour beyond the screenshots, Python 3.11/3.13 for the new layers (CI matrix defined but not run).

## 6. Actual coverage
Gated scope (everything except the UI), branch coverage: **98.37 %** (gate 95 %), project venv; **98.50 %** in the clean 3.12 environment
(that environment reported a different statement count, so the two figures are not directly comparable).
UI (reported separately, not gated): **77 %** branch+line coverage from the smoke tests (`pytest tests/ui --cov=loanflow.ui`).

## 7. Launch instructions
```bash
pip install --require-hashes -r requirements-app.lock && pip install --no-deps -e .
python scripts/launch_demo.py        # API http://127.0.0.1:8000/api/v1/docs, UI http://127.0.0.1:8501
```

## 8. Demo login setup
`python scripts/setup_demo.py` generates five accounts with random passwords into `data/local/demo_credentials.txt` (git-ignored).
`--reset` recreates the database. See `docs/AUTHENTICATION_AND_RBAC.md`.

## 9. Screenshot locations
`docs/screenshots/01-executive-dashboard.png` … `07-audit-governance.png` (required set) plus `00-sign-in.png`, `08-demo-mode.png`.
Reviewed visually at 1440×900; 1280×720 and 1920×1080 renders of the dashboard, control tower and integration pages were also checked
(not committed). Defects found and fixed during QA: collapsed/overlapping bar charts, truncated chart labels, auto-discovered `pages/`
folder showing raw page names before sign-in (renamed), sidebar brand placement, KPI text wrapping, mid-word wrapping of the checkpoint
tile, a broken integrations card (caught by the smoke tests), `latest #None` text, canvas-only row selection (replaced by an accessible selector).

## 10. Demonstration scenario results
`python scripts/run_demo_flow.py` over real HTTP: eligible → pending human review (then approved by the underwriter account);
incomplete-docs, identity-mismatch, compliance-match, income-mismatch, prompt-injection → returned for information; high-debt → policy
ineligible; bureau-failure → failed safely, then recovered to pending human review after the simulated service was set to `standard`;
duplicate → original returned; recovery → interrupted before `credit`, resumed from checkpoint to pending human review. Audit chain intact
after each run. Headless engine check (`run_scenarios.py`): 10/10 matched expected outcome and reason.

## 11. Security limitations
Demo authentication only (no MFA/SSO/reset, one process, one SQLite connection serialised by a lock, no TLS, rate limit keyed on socket
address). Bearer tokens live in Streamlit session memory. The audit log and checkpoints share a host: tamper-**evident**, not tamper-proof,
and the anchor is not independent. The mock LLM is deterministic; no external model was exercised in Phase 4. Scenario controls
mutate in-memory simulation state (reset on restart; per-process breakers). Document upload accepts PDFs only, 1 MiB. Dependency
advisory GHSA-rr9w-vmjp-9cg9 (Pillow, transitive via Streamlit) is accepted and documented. Transitive licences were not audited
package by package. The demo must not be exposed to the internet.

## 12. Git status and commit summary
Phase-4 commits on top of `19a1dd4`: auth foundation · FastAPI service · deps/locks · Streamlit UI · demo launcher · fix · docs/screenshots.
Never pushed; no remote. All commits carry the maintainer's configured author identity and personal e-mail (see `docs/PUBLISHING.md`).
No `LICENSE` file exists: MIT will be added only on the maintainer's confirmation.

## 13. Recommended Phase 5 plan
1. Decide licence and publishing (LICENSE, private repo, first CI run; fix whatever the Actions run reveals on 3.11/3.13).
2. Containerised, isolated demo (non-root image, read-only FS, per-session database, TTL reset) before any shared hosting.
3. Replace demo auth with OIDC (see the SSO path in `docs/AUTHENTICATION_AND_RBAC.md`); move sessions and rate limits off SQLite.
4. Postgres + connection pool to remove the global request lock; background job runner for workflows with progress streaming.
5. Evaluate an external LLM provider behind the existing gate with a measured, reproducible evaluation set (no claims without a run).
6. Independent audit anchor (object-lock storage / transparency log) and signed exports.
7. Browser end-to-end tests (Playwright) wired into CI, plus accessibility checks.
8. Disabled `BookingGateway` → designed, human-gated simulated booking only after threat-model review (still no real money movement).
