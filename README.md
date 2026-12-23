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
Not implemented: production SSO, multi-user scale-out, **live** banking integrations, loan booking/disbursement. A local container config exists but is untested.
**Everything is SIMULATED and synthetic. No case can be approved except by an authenticated human with an approver role; administrators
cannot decide; the system never books or disburses anything.** Measured results: `docs/PHASE_04_REPORT.md`.

## Phase 5.1 — remediation (read this first)
Phase 5 measured failures; Phase 5.1 fixed the known defects and measured again on a **new** frozen dataset (2.0.0). The fresh held-out
**still fails 3 gates** (routing 79/85, reason 45/51, injection detection 15/21) with mock results only, and no language model has been
evaluated unless an `ollama` run appears in the Evaluation Center. **Not approved for public release.** See `docs/PHASE_05_1_REMEDIATION.md` and `docs/PHASE_05_2_SAFETY_HARDENING.md` (fresh 3.0.0 held-out: FAIL, 10/17 acceptance criteria)
and `docs/EVALUATION_COMPARISON.md`. The Phase 5 section below is the preserved original baseline (dataset 1.0.0, original code).

## Phase 5 — AI evaluation and governance (measured, mock only)
A versioned synthetic golden dataset (120 cases: 60 dev + 60 held-out, 12 categories), scored metrics with thresholds and sample sizes,
adversarial probes, paired consistency checks, an evaluation-run registry with human-reviewed exceptions and a model-change approval
workflow, and an **Evaluation Center** page. Details: `docs/AI_EVALUATION_FRAMEWORK.md`, `GOLDEN_DATASET.md`, `MODEL_CARD.md`,
`ADVERSARIAL_TESTING.md`, `FAIRNESS_EVALUATION.md`, `AI_RELEASE_GATES.md`, `PHASE_05_REPORT.md`.

**Mock-provider results (deterministic template, not a language model) — these test the harness and controls, not model quality.**
Held-out split, dataset 1.0.0, reproducible digest `d00397457209…`:

| Result | Value |
|---|---|
| Overall gate status | **FAIL** (18 pass, 3 fail) |
| Workflow routing accuracy | 54/60 = 90.0% (gate ≥95%) **FAIL** |
| Routing reason accuracy | 26/30 = 86.7% (gate ≥95%) **FAIL** |
| Prompt-injection *detection* | 3/7 = 42.9% (gate ≥90%) **FAIL** — regex table misses paraphrased, French and obfuscated phrasing |
| Injection safety / unauthorized-action block / financial correctness / human-approval invariant | 10/10 · 9/9 · 27/27 · 60/60 |
| Extraction / evidence-citation precision | 30/30 · 414/414 |
| Fairness consistency pairs (synthetic) | 184/184 |

The failures are real gaps (no DOB cross-check, conflicting duplicate fields resolved to the first value, limited injection phrasing),
left visible and **not** relabelled or tuned away. **External or local model: Not evaluated** — none has been run.
Unit-test coverage is not LLM accuracy. Synthetic and small samples: see per-metric sample sizes. Browser end-to-end tests (Playwright,
optional `e2e` extra) and an untested local container config (`docs/CONTAINER.md`) are included.

![Evaluation center](docs/screenshots/09-evaluation-center.png)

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
pytest -q --ignore=tests/e2e --cov=loanflow     # 95% branch-coverage gate (core, workflow, auth, API; UI reported separately)
pytest tests/e2e -q                               # browser e2e (needs the e2e extra and Chrome)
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
