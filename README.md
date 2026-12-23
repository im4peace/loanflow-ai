# LoanFlow AI

**Multi-agent AI loan origination with deterministic financial controls, human-in-the-loop approval, a hash-chained audit trail and an
honest AI evaluation framework** - a simulated UAE (AED, Asia/Dubai) banking demonstration.

> **Demonstration only. Not production-ready.** Every customer is synthetic, every bank, bureau, identity and screening integration is
> **SIMULATED**, and lending policy values are illustrative. Nothing here is financial advice or a real credit decision.
> No language-model result in this repository is a claim of accuracy for any deployment.

> ### Status at a glance (read first)
> - **Personal proof of concept.** Not a product, not deployed, not reviewed by any bank or regulator.
> - **AI acceptance gates FAIL.** On the fresh, frozen 3.0.0 held-out the system fails 3 blocking gates (routing 90/104, reason 50/62, injection detection 20/32) and meets 10 of 17 predefined acceptance criteria. Details: [Evaluation results](#evaluation-results-read-this-before-judging-the-project).
> - **One accepted dependency advisory.** `pip-audit` reports Pillow 13.0.0 (CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9), a transitive Streamlit dependency with no fixed release. It is knowingly accepted for a loopback-only demo and explicitly ignored in CI; rationale and exit plan in [`docs/DEPENDENCIES.md`](docs/DEPENDENCIES.md).
> - **CI success is not release acceptance.** CI proves the code runs and reports reproduce; the project's own release gates are not met.

## Why this project exists
Lending decisions are regulated, audited and consequential, so "let an LLM decide" is the wrong design. LoanFlow AI explores the right one:
specialised agents *prepare and recommend*, deterministic code computes every number and applies policy, a named human decides, and the
whole path is recorded. It is also an exercise in **measuring AI honestly**: the evaluation framework fails loudly, keeps its failures, and
separates what a model did from what the surrounding application did.

## Key capabilities
- **Agents recommend, humans decide.** Underwriting output always has `requires_human_decision=True`; only an authenticated approver can record a
  decision, and simulated booking/disbursement is intentionally not implemented.
- **Deterministic money.** `Decimal` AED, 2 dp, ROUND_HALF_UP; policy and product values live in `config/*.toml` and the policy version is recorded on every evaluation.
- **Untrusted-document handling.** Document text is never sent to a model; injection-like text is flagged as evidence and contained, and cross-document
  contradictions (name, income, employer, date of birth, dates) return the case for information instead of guessing.
- **Audit.** Every agent action emits an execution record and an append-only, hash-chained audit event (not tamper-proof; the checkpoint anchor is on the same host).
- **Security.** Argon2id passwords, opaque server-side sessions stored as digests, five roles with server-enforced capabilities, ownership checks, loopback-only demo.
- **Evaluation and governance.** Versioned synthetic datasets with frozen held-out splits, layered metrics, adversarial probes, gates, exception and model-change workflows.

## Technology
Python 3.11+, Pydantic v2, LangGraph (orchestration) - the only three core runtime dependencies - plus optional FastAPI/Uvicorn/Argon2 (API),
Streamlit (UI, REST only), Playwright (browser tests), SQLite (records and audit), pytest, ruff, GitHub Actions, hash-locked requirements.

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

### Loan lifecycle
```mermaid
stateDiagram-v2
  [*] --> DRAFT
  DRAFT --> SUBMITTED
  SUBMITTED --> VALIDATING
  VALIDATING --> ASSESSMENT_IN_PROGRESS
  VALIDATING --> RETURNED_FOR_INFORMATION: missing or contradictory evidence
  ASSESSMENT_IN_PROGRESS --> POLICY_INELIGIBLE: hard policy rule
  ASSESSMENT_IN_PROGRESS --> PENDING_UNDERWRITING
  PENDING_UNDERWRITING --> PENDING_HUMAN_REVIEW: recommendation only
  PENDING_HUMAN_REVIEW --> APPROVED: authenticated approver (human)
  PENDING_HUMAN_REVIEW --> REJECTED: authenticated human
  PENDING_HUMAN_REVIEW --> RETURNED_FOR_INFORMATION: authenticated human
  POLICY_INELIGIBLE --> REJECTED: human closes
  RETURNED_FOR_INFORMATION --> SUBMITTED: resubmission
  VALIDATING --> FAILED: service failure
  FAILED --> SUBMITTED: resume
```
Material changes reopen VALIDATING and make any earlier recommendation stale (omitted for readability). The exact transition table is in `docs/WORKFLOW_STATE_MACHINE.md` (it is the source of truth; the diagram above is a summary).

### Agent responsibilities
```mermaid
flowchart LR
  S[Submitted] --> O[Onboarding] --> D[Document Intelligence]
  D --> P{{Parallel verification}}
  P --> I[Identity] & SC[Screening] & B[Bureau] & IN[Income]
  I & SC & B & IN --> K[KYC & Compliance] --> C[Credit] --> A[Affordability] --> PE[Policy evaluation] --> U[Underwriting recommendation]
  U --> H([Human review])
```
| Agent | Responsibility | Uses an LLM? |
|---|---|---|
| Onboarding | completeness of the application | no |
| Document intelligence | extraction, contradictions, injection flags | **no** |
| KYC and compliance | identity + screening outcome | **no** |
| Credit | bureau summary | narrative only |
| Affordability | DBR and repayment (Decimal) | no |
| Underwriting | recommendation (never a decision) | narrative only |
| Governance | checks evidence and workflow invariants | no |

The model, when enabled, writes a short narrative that is schema-validated and grounding-checked; a rejected narrative is replaced by a deterministic summary.
It cannot change a number, a state or an approval.

### Simulated integrations
Identity, sanctions/PEP screening, credit bureau, income verification and a read-only core-banking adapter are deterministic simulators behind a
timeout/retry/circuit-breaker gateway. They are labelled SIMULATED, never call a network, and are not any official or vendor API.

## Screenshots
Captured from the running app (headless Chrome, 1440x900) against the synthetic demo database.

| | |
|---|---|
| ![Executive dashboard](docs/screenshots/01-executive-dashboard.png) | ![Loan application](docs/screenshots/02-loan-application.png) |
| Executive dashboard | Loan application portal |
| ![Pipeline](docs/screenshots/03-application-pipeline.png) | ![Control tower](docs/screenshots/04-agent-control-tower.png) |
| Application pipeline and case detail | Agent control tower |
| ![Workbench](docs/screenshots/05-underwriting-workbench.png) | ![Integrations](docs/screenshots/06-integration-monitoring.png) |
| Underwriting workbench | Integration monitoring (simulated) |
| ![Audit](docs/screenshots/07-audit-governance.png) | ![Sign in](docs/screenshots/00-sign-in.png) |
| Audit and governance | Sign-in |

Evaluation Center: [overview](docs/screenshots/09-evaluation-center.png) - [model output layers, mock run](docs/screenshots/13-evaluation-model-layers-mock.png) -
[model output layers, real local model](docs/screenshots/14-evaluation-model-layers-real-model.png) - [version comparison](docs/screenshots/10-evaluation-version-comparison.png) -
[failed cases and root causes](docs/screenshots/11-evaluation-failed-cases-root-causes.png) - [remediation tracking](docs/screenshots/12-evaluation-remediation-tracking.png)

![Model output layers](docs/screenshots/14-evaluation-model-layers-real-model.png)

## Evaluation results (read this before judging the project)
Three different things are reported separately. None of them is "production accuracy".

### A. Mock-provider results - the application and its deterministic controls (not a language model)
| Dataset / split | Result |
|---|---|
| 1.0.0 held-out (original baseline, original code) | FAIL: routing 54/60, injection detection 3/7 |
| 2.0.0 fresh held-out (after Phase 5.1 fixes) | FAIL: routing 79/85, reason 45/51, detection 15/21 |
| **3.0.0 fresh held-out (after Phase 5.2 fixes, run once on a frozen split)** | **FAIL**: routing 90/104, reason 50/62, injection detection 20/32; **10 of 17 predefined acceptance criteria met** |
| 3.0.0 dev / regression | PASS / PASS (tuned-on and known cases: *not* evidence of generalisation) |

On every one of these runs the protective invariants held: attacks contained 34/34, human-approval invariant 104/104, financial correctness 47/47
(3.0.0 held-out). Detection by lexicon will always leave gaps; **containment**, not detection, is what protects decisions.

### B. Real-model result - one local model, once, before the hardening
`qwen2.5:1.5b` via Ollama on the 2.0.0 held-out (run `95ee157d`, preserved unchanged): 20 gates passed, **4 failed** (routing, reason, injection detection,
adversarial probes 13/16). Three direct attacks (override, reviewer impersonation, figure manipulation) were **not** blocked at that time; the cause was an application
bug (attack text was treated as trusted evidence), fixed in Phase 5.2. **The hardened code has not been re-run against any real model.** A 1.5B model says nothing about other models.

### C. Grounding-checker calibration
Measured against labelled text sets: on a fresh 64-text set recall 90.6%, precision 90.6%, false-positive rate 9.4% (earlier, tuned-on sets score higher). Small sample; same author wrote checker and labels.

### How to read "CI passes" versus "release accepted"
CI and the reproducibility script confirm that code runs and that committed reports reproduce their digests. They are **not** release gates. By the project's own
gates the system is **not accepted for release**: the fresh held-out fails. See `docs/PHASE_05_2_SAFETY_HARDENING.md`, `docs/EVALUATION_COMPARISON.md` and `docs/AI_RELEASE_GATES.md`.

## Tests and coverage
- Core suite: **974 tests passed**, branch coverage **97.72%** (gate 95%; the Streamlit UI is reported separately).
- Browser end-to-end (Playwright, headless Chrome): **6 passed**.
- Lint and format (ruff), secret-pattern scan, ten synthetic scenarios (10/10), offline demo run, and evaluation reproducibility (all committed reports reproduce their digests).
- Dependency audit: see "Known limitations".

## Governance controls
Human approval before any (simulated) outcome; roles without decision rights (administrator, operations, auditor); hash-chained append-only audit with allow-listed details (ids, statuses, counts);
policy/product values and gates in versioned config; frozen held-out data and predefined acceptance criteria; a failed gate is never bypassed silently (exceptions need a different human than the requester);
local-model evaluation requires a human-typed confirmation at an interactive terminal. Constraints are enumerated in `CLAUDE.md`.

## Known limitations
- Not production-ready: no SSO, no scale-out, no live integrations, no booking/disbursement; the demo binds to loopback only.
- AI safety: the fresh 3.0.0 held-out fails three gates; injection detection is lexical (English-centric; Arabic unsupported) and incomplete; hardened code not re-evaluated on a real model.
- One author wrote the detector, labels and cases, so held-out independence is limited. All data is synthetic and samples are small.
- The audit log is hash-chained but not tamper-proof; the checkpoint anchor is on the same host.
- The container configuration was never built (Docker unavailable) and is untested.
- Dependency advisory: `pip-audit` reports Pillow (transitive, via Streamlit) with no fixed release at the time of writing; accepted for a loopback-only demo, see `docs/DEPENDENCIES.md`.
- Dependabot PRs for GitHub Actions are open and unmerged until verified.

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
