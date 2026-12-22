# LoanFlow AI

Multi-agent AI loan origination and decision orchestration — a **simulated UAE banking demonstration**.

> **Demonstration only.** All customers are synthetic, all bank/bureau/KYC integrations are simulated,
> and lending policies are illustrative. Nothing here is financial advice or a real credit decision.

## Principles
Deterministic Decimal finance · agents recommend, humans decide · human approval before simulated booking ·
full audit trail · offline-reproducible tests (mock LLM) · no secrets, no real data.

## Status — Phase 4 complete (secure API, authenticated review, dashboards)
Everything from Phases 1–3 plus a **versioned FastAPI service** (`/api/v1`, OpenAPI), **Argon2id + expiring-session authentication with
five server-enforced roles**, application-level access control, a **Streamlit dashboard** that talks to the API only, executive metrics
computed from stored records, an agent control tower, an underwriting workbench with server-verified reviewer identity, integration
monitoring with controlled failure scenarios, an audit/governance console, and a one-command localhost demo that runs the ten scenarios.
Not implemented: production SSO, multi-user scale-out, **live** banking integrations, loan booking/disbursement, Docker.
**Everything is SIMULATED and synthetic. No case can be approved except by an authenticated human with an approver role; administrators
cannot decide; the system never books or disburses anything.** Measured results: `docs/PHASE_04_REPORT.md`.

## Screenshots
Captured from the running app (headless Chrome, 1440×900) against the synthetic demo database.

| | |
|---|---|
| ![Executive dashboard](docs/screenshots/01-executive-dashboard.png) | ![Loan application](docs/screenshots/02-loan-application.png) |
| Executive dashboard | Loan application portal |
| ![Pipeline](docs/screenshots/03-application-pipeline.png) | ![Control tower](docs/screenshots/04-agent-control-tower.png) |
| Application pipeline and case detail | Agent control tower |
| ![Workbench](docs/screenshots/05-underwriting-workbench.png) | ![Integrations](docs/screenshots/06-integration-monitoring.png) |
| Underwriting workbench | Integration monitoring (simulated) |
| ![Audit](docs/screenshots/07-audit-governance.png) | ![Sign in](docs/screenshots/00-sign-in.png) |
| Audit & governance | Sign-in |

## Architecture
```mermaid
flowchart LR
  UI[Streamlit UI] -- REST + bearer session --> API[FastAPI /api/v1]
  API --> AUTH[AuthService<br/>Argon2id, sessions, RBAC]
  API --> SVC[Application services<br/>submission, documents, approval]
  SVC --> WF[LangGraph workflow]
  WF --> AG[Agents - recommend only]
  WF --> GW[Integration gateway]
  GW --> SIM[SIMULATED identity / screening / bureau / income / core read-only]
  SVC --> DB[(SQLite: records + hash-chained audit)]
  AUTH --> DB
  AG --> POL[Deterministic Decimal finance + policy]
  DB -.-> CP[Signed local checkpoints<br/>simulated anchor]
```
Agent workflow (each box emits an `AgentExecution` and audit events; nothing here can approve a loan):
```mermaid
flowchart LR
  S[Submitted] --> O[Onboarding] --> D[Document Intelligence]
  D --> P{{Parallel verification}}
  P --> I[Identity] & SC[Screening] & B[Bureau] & IN[Income]
  I & SC & B & IN --> K[KYC & Compliance] --> C[Credit] --> A[Affordability] --> PE[Policy evaluation] --> U[Underwriting recommendation]
  U --> H([Human review: authenticated reviewer decides])
  O -. missing docs / mismatch .-> R([Returned for information])
  PE -. hard rule fails .-> X([Policy ineligible])
  P -. service failure .-> F([Failed - resumable from checkpoint])
```
Integration pattern: adapter (pure, deterministic) → timeout/retry/circuit breaker → gateway (idempotent, audited, only persistence point).

## Install
Requires Python 3.11+.
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install --require-hashes -r requirements-dev.lock   # reproducible, hash-verified
pip install --no-deps -e .
# or, unpinned: pip install -r requirements-dev.txt
cp .env.example .env     # optional; defaults need no secrets
```

## Run the demo (localhost only)
```bash
pip install --require-hashes -r requirements-app.lock && pip install --no-deps -e .
python scripts/launch_demo.py     # creates local demo users, starts API :8000 and UI :8501 on 127.0.0.1
# credentials: data/local/demo_credentials.txt (random, git-ignored)   walkthrough: docs/DEMO_WALKTHROUGH.md
python scripts/run_demo_flow.py   # headless: all ten scenarios + one human decision over the real HTTP API
```
The servers refuse a non-loopback bind. Do not expose a writable demo instance publicly. Docs: `docs/USER_GUIDE.md`,
`docs/API_REFERENCE.md`, `docs/AUTHENTICATION_AND_RBAC.md`.

## Verify
```bash
ruff check . && ruff format --check .
pytest -q --cov=loanflow     # 95% branch-coverage gate (core, workflow, auth, API; UI reported separately)
python scripts/run_demo.py    # one synthetic application end to end, offline
python scripts/run_scenarios.py --trace   # ten synthetic scenarios with execution traces
python scripts/scan_secrets.py            # secret-pattern scan
python -m loanflow.audit_cli verify --db PATH [--checkpoint-dir DIR]   # audit verification (key via env)
```

## Configuration
Defaults need no secrets: `LOANFLOW_LLM_PROVIDER=mock`. A real model requires **both** `LOANFLOW_LLM_PROVIDER=external` and
`LOANFLOW_LLM_ALLOW_EXTERNAL=true`, plus `LOANFLOW_LLM_BASE_URL`, `LOANFLOW_LLM_MODEL` and `LLM_API_KEY` in the environment (never in files).
LangSmith tracing is forced off unless you explicitly enable it.

## Quick example
```python
from decimal import Decimal
from loanflow.finance.calculations import monthly_repayment, total_repayment

monthly_repayment(Decimal("100000"), Decimal("12"), 12)  # Decimal('8884.88')
```

## Layout
```
config/   illustrative policy and products (TOML)
docs/     PRD, ARCHITECTURE, BACKLOG, AI_GOVERNANCE, AGENT_DESIGN, WORKFLOW_STATE_MACHINE,
          AUDIT_AND_TRACEABILITY, TEST_STRATEGY, PHASE_02_REPORT, INTEGRATION_ARCHITECTURE, API_CONTRACTS,
          DOCUMENT_INTELLIGENCE, INTEGRATION_TEST_STRATEGY, THREAT_MODEL, DEPENDENCIES, PHASE_03_REPORT,
          API_REFERENCE, USER_GUIDE, AUTHENTICATION_AND_RBAC, DEMO_WALKTHROUGH, PUBLISHING, PHASE_04_REPORT
scripts/  run_demo.py, run_scenarios.py, scan_secrets.py, setup_demo.py, launch_demo.py, run_demo_flow.py
src/loanflow/{domain,finance,policy,synthetic}   deterministic core
src/loanflow/{llm,persistence,workflow,agents,orchestration}   Phase 2 layers
src/loanflow/{integrations,documents}   Phase 3: SIMULATED adapters, untrusted-document handling
src/loanflow/{scenarios,audit_cli,secretscan}.py
src/loanflow/{auth,api}   Phase 4: Argon2/session auth, FastAPI service; src/loanflow/ui  Streamlit (REST only)
tests/unit/  tests/api/  tests/ui/  tests/integration/ (multi-process)
```
See `CLAUDE.md` for engineering constraints, `docs/PHASE_04_REPORT.md` for measured results and known limitations, and `docs/PUBLISHING.md` before pushing.
Licensed under the MIT License (see `LICENSE`; dependency licences: `docs/LICENSES.md`).
