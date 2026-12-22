# LoanFlow AI

Multi-agent AI loan origination and decision orchestration — a **simulated UAE banking demonstration**.

> **Demonstration only.** All customers are synthetic, all bank/bureau/KYC integrations are simulated,
> and lending policies are illustrative. Nothing here is financial advice or a real credit decision.

## Principles
Deterministic Decimal finance · agents recommend, humans decide · human approval before simulated booking ·
full audit trail · offline-reproducible tests (mock LLM) · no secrets, no real data.

## Status — Phase 2 complete (orchestration foundation)
Implemented: deterministic finance and policy core; LLM abstraction (offline mock by default, opt-in external adapter);
SQLite persistence with migrations; 11-state application lifecycle; trusted human approval boundary; agent framework with
retries, timeouts and idempotency; Onboarding, Credit, Affordability, Underwriting and Governance agents; LangGraph workflow
with persistent checkpoints and resume; hash-chained audit log with verification.
Not implemented: API, UI, Document Intelligence, KYC, simulated booking, Docker, real authentication (see `docs/BACKLOG.md`).
**No case can be approved except by an authenticated human; the system never books or disburses anything.**

## Install
Requires Python 3.11+.
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env     # optional; Phase 1 needs no secrets
```

## Verify
```bash
ruff check . && ruff format --check .
pytest -q --cov=loanflow     # 95% branch-coverage gate
python scripts/run_demo.py    # one synthetic application end to end, offline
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
          AUDIT_AND_TRACEABILITY, TEST_STRATEGY, PHASE_02_REPORT
scripts/  run_demo.py (offline end-to-end trace)
src/loanflow/{domain,finance,policy,synthetic}   deterministic core
src/loanflow/{llm,persistence,workflow,agents,orchestration}   Phase 2 layers
src/loanflow/{api,ui}   placeholders for later phases
tests/unit/
```
See `CLAUDE.md` for engineering constraints and `docs/PHASE_02_REPORT.md` for measured results and known limitations.
No license has been chosen yet.
