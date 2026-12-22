# CLAUDE.md — LoanFlow AI

Multi-agent AI loan origination demo (UAE, AED, Asia/Dubai). **Simulated banking only; synthetic data only.**

## Non-negotiable architectural constraints
1. Domain logic (`domain/`, `finance/`, `policy/`, `synthetic/`) must not import LLM, agent, API, UI or
   persistence code. Enforced by `tests/unit/test_architecture.py`.
2. Money is `Decimal` (AED, 2 dp, ROUND_HALF_UP). No floats in `finance/`. Reject float/bool/NaN inputs.
3. Agents may **recommend**; they never make binding credit decisions. `UnderwritingRecommendation`
   always has `requires_human_decision=True`. Only a named human creates an `ApprovalDecision`.
4. Simulated booking/disbursement requires a recorded human approval. No code path may skip it.
5. Every agent action emits an `AgentExecution` and an `AuditEvent` (append-only, hash-chained).
6. Policy and product values live in `config/*.toml`, never hardcoded. Policy version is recorded
   on every evaluation.
7. No real customer data. Synthetic IDs use the `SYN-` prefix. Label all integrations "SIMULATED".
8. No secrets in the repo. Read keys from environment only; `.env` is git-ignored.
9. Tests must run offline with the mock LLM provider. No paid API calls in CI.
10. Never state accuracy/performance numbers that were not measured by a committed, reproducible run.

## Quality gates (all must pass before commit)
```
ruff check .
ruff format --check .
pytest -q
```
- New behaviour needs tests first (TDD), including boundaries and invalid inputs.
- No new dependency without a stated need in the PR/commit message.
- Report real command output, never estimated results.

## Git discipline
- Atomic conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`, `ci:`).
- Never rewrite history or alter dates. Never push without explicit user approval.

## Layout
`src/loanflow/{domain,finance,policy,synthetic}` pure core · `agents,llm,api,ui,persistence` later phases ·
`config/` illustrative policy and products · `docs/` PRD, architecture, backlog, governance.
