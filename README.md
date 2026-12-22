# LoanFlow AI

Multi-agent AI loan origination and decision orchestration — a **simulated UAE banking demonstration**.

> **Demonstration only.** All customers are synthetic, all bank/bureau/KYC integrations are simulated,
> and lending policies are illustrative. Nothing here is financial advice or a real credit decision.

## Principles
Deterministic Decimal finance · agents recommend, humans decide · human approval before simulated booking ·
full audit trail · offline-reproducible tests (mock LLM) · no secrets, no real data.

## Status — Phase 1 (Product & Domain Foundation)
Implemented: typed domain models, repayment/DBR/schedule/affordability calculations (reducing and flat),
configurable policy engine, seeded synthetic data, unit tests, CI.
Not yet implemented: agents, LLM providers, API, UI, persistence, Docker (see `docs/BACKLOG.md`).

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
pytest -q
```

## Quick example
```python
from decimal import Decimal
from loanflow.finance.calculations import monthly_repayment, total_repayment

monthly_repayment(Decimal("100000"), Decimal("12"), 12)  # Decimal('8884.88')
```

## Layout
```
config/   illustrative policy and products (TOML)
docs/     PRD, ARCHITECTURE, BACKLOG, AI_GOVERNANCE
src/loanflow/{domain,finance,policy,synthetic}   deterministic core
src/loanflow/{agents,llm,api,ui,persistence}     placeholders for later phases
tests/unit/
```
See `CLAUDE.md` for engineering constraints. No license has been chosen yet.
