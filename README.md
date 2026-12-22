# LoanFlow AI

Multi-agent AI loan origination and decision orchestration — a **simulated UAE banking demonstration**.

> **Demonstration only.** All customers are synthetic, all bank/bureau/KYC integrations are simulated,
> and lending policies are illustrative. Nothing here is financial advice or a real credit decision.

## Principles
Deterministic Decimal finance · agents recommend, humans decide · human approval before simulated booking ·
full audit trail · offline-reproducible tests (mock LLM) · no secrets, no real data.

## Status — Phase 3 complete (simulated integrations and document intelligence)
Implemented: everything from Phase 2 plus a reusable **simulated integration framework** (typed contracts, timeouts, bounded retries,
circuit breaker, idempotency, sanitized audit); simulated identity, sanctions-screening, AECB-*style* credit-bureau and employer/salary
adapters; **Document Intelligence** (defensive PDF text extraction, classification, evidence-referenced field extraction, injection flagging);
a **KYC & Compliance Agent**; a simulated core-banking adapter (read-only; booking exists only as a disabled future interface);
a LangGraph workflow with parallel verification, safe failure paths and resume; duplicate-submission prevention; signed **external audit
checkpoints** with truncation detection and a verification CLI; hash-locked dependencies, vulnerability scanning and secret scanning.
Not implemented: API, UI, production authentication, **live** banking integrations, loan booking/disbursement, Docker (see `docs/BACKLOG.md`).
**Every integration is SIMULATED. No case can be approved except by an authenticated human; the system never books or disburses anything.**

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

## Verify
```bash
ruff check . && ruff format --check .
pytest -q --cov=loanflow     # 95% branch-coverage gate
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
          DOCUMENT_INTELLIGENCE, INTEGRATION_TEST_STRATEGY, THREAT_MODEL, DEPENDENCIES, PHASE_03_REPORT
scripts/  run_demo.py, run_scenarios.py, scan_secrets.py
src/loanflow/{domain,finance,policy,synthetic}   deterministic core
src/loanflow/{llm,persistence,workflow,agents,orchestration}   Phase 2 layers
src/loanflow/{integrations,documents}   Phase 3: SIMULATED adapters, untrusted-document handling
src/loanflow/{scenarios,audit_cli,secretscan}.py
src/loanflow/{api,ui}   placeholders for later phases
tests/unit/  tests/integration/ (multi-process)
```
See `CLAUDE.md` for engineering constraints and `docs/PHASE_03_REPORT.md` for measured results and known limitations.
No license has been chosen yet.
