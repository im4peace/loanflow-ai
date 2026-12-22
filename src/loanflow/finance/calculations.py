"""Deterministic loan maths.

All amounts are AED ``Decimal``. Floats and bools are rejected rather than coerced.
Results are rounded to 2 dp with ROUND_HALF_UP. The repayment schedule is the single
source of truth: the final instalment absorbs rounding residue so the closing balance
is exactly zero, and ``total_repayment`` is the sum of the schedule.
"""

from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict

from loanflow.domain.enums import RateMethod
from loanflow.domain.errors import InvalidFinancialInputError

CENT = Decimal("0.01")
MAX_TENOR_MONTHS = 600
MAX_AMOUNT = Decimal("1000000000")  # 1bn AED sanity cap


def _q(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def _decimal(value: Any, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, Decimal | int):
        raise InvalidFinancialInputError(
            f"{name} must be a Decimal or int, got {type(value).__name__}"
        )
    d = Decimal(value)
    if not d.is_finite():
        raise InvalidFinancialInputError(f"{name} must be finite")
    return d


def _validate_loan(
    principal: Any, annual_rate_pct: Any, months: Any
) -> tuple[Decimal, Decimal, int]:
    p = _decimal(principal, "principal")
    r = _decimal(annual_rate_pct, "annual_rate_pct")
    if p <= 0:
        raise InvalidFinancialInputError("principal must be positive")
    if p > MAX_AMOUNT:
        raise InvalidFinancialInputError("principal exceeds sanity limit")
    if r < 0 or r > 100:
        raise InvalidFinancialInputError("annual_rate_pct must be between 0 and 100")
    if isinstance(months, bool) or not isinstance(months, int):
        raise InvalidFinancialInputError("months must be an int")
    if months < 1 or months > MAX_TENOR_MONTHS:
        raise InvalidFinancialInputError(f"months must be between 1 and {MAX_TENOR_MONTHS}")
    return p, r, months


class ScheduleRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    installment: int
    payment: Decimal
    principal: Decimal
    interest: Decimal
    closing_balance: Decimal


def monthly_repayment(
    principal: Decimal,
    annual_rate_pct: Decimal,
    months: int,
    method: RateMethod = RateMethod.REDUCING,
) -> Decimal:
    """Regular monthly instalment (the final instalment may differ by rounding residue)."""
    p, r, n = _validate_loan(principal, annual_rate_pct, months)
    method = RateMethod(method)
    if method is RateMethod.FLAT:
        interest = p * (r / 100) * Decimal(n) / 12
        return _q((p + interest) / n)
    if r == 0:
        return _q(p / n)
    i = r / 100 / 12
    factor = (1 + i) ** n
    return _q(p * i * factor / (factor - 1))


def repayment_schedule(
    principal: Decimal,
    annual_rate_pct: Decimal,
    months: int,
    method: RateMethod = RateMethod.REDUCING,
) -> list[ScheduleRow]:
    p, r, n = _validate_loan(principal, annual_rate_pct, months)
    method = RateMethod(method)
    payment = monthly_repayment(p, r, n, method)
    rows: list[ScheduleRow] = []
    balance = p

    if method is RateMethod.FLAT:
        total_interest = _q(p * (r / 100) * Decimal(n) / 12)
        base_interest = _q(total_interest / n)
        base_principal = _q(p / n)
        interest_left = total_interest
        for k in range(1, n + 1):
            if k == n:
                princ, intr = balance, interest_left
            else:
                princ, intr = base_principal, base_interest
            balance = _q(balance - princ)
            interest_left = _q(interest_left - intr)
            rows.append(
                ScheduleRow(
                    installment=k,
                    payment=_q(princ + intr),
                    principal=princ,
                    interest=intr,
                    closing_balance=balance,
                )
            )
        return rows

    i = r / 100 / 12
    for k in range(1, n + 1):
        intr = _q(balance * i)
        princ = balance if k == n else _q(payment - intr)
        balance = _q(balance - princ)
        rows.append(
            ScheduleRow(
                installment=k,
                payment=_q(princ + intr),
                principal=princ,
                interest=intr,
                closing_balance=balance,
            )
        )
    return rows


def total_repayment(
    principal: Decimal,
    annual_rate_pct: Decimal,
    months: int,
    method: RateMethod = RateMethod.REDUCING,
) -> Decimal:
    return sum(
        (row.payment for row in repayment_schedule(principal, annual_rate_pct, months, method)),
        Decimal("0.00"),
    )


def debt_burden_ratio(monthly_obligations: Decimal, gross_monthly_income: Decimal) -> Decimal:
    """Total monthly debt obligations divided by gross monthly income (unrounded Decimal)."""
    obligations = _decimal(monthly_obligations, "monthly_obligations")
    income = _decimal(gross_monthly_income, "gross_monthly_income")
    if obligations < 0:
        raise InvalidFinancialInputError("monthly_obligations must not be negative")
    if income <= 0:
        raise InvalidFinancialInputError("gross_monthly_income must be positive")
    return obligations / income


class AffordabilityAssessment(BaseModel):
    """Demonstration affordability result. Advisory input to underwriting, not a decision."""

    model_config = ConfigDict(frozen=True)

    gross_monthly_income: Decimal
    existing_obligations: Decimal
    proposed_repayment: Decimal
    debt_burden_ratio: Decimal
    max_dbr: Decimal
    max_affordable_repayment: Decimal
    is_affordable: bool
    disclaimer: str = "Demonstration calculation only; not a credit decision."


def assess_affordability(
    gross_monthly_income: Decimal,
    existing_obligations: Decimal,
    proposed_repayment: Decimal,
    max_dbr: Decimal,
) -> AffordabilityAssessment:
    """Compare (existing + proposed) / income to ``max_dbr`` (inclusive boundary)."""
    income = _decimal(gross_monthly_income, "gross_monthly_income")
    existing = _decimal(existing_obligations, "existing_obligations")
    proposed = _decimal(proposed_repayment, "proposed_repayment")
    cap = _decimal(max_dbr, "max_dbr")
    if proposed < 0:
        raise InvalidFinancialInputError("proposed_repayment must not be negative")
    if cap <= 0 or cap > 1:
        raise InvalidFinancialInputError("max_dbr must be in (0, 1]")
    dbr = debt_burden_ratio(existing + proposed, income)
    headroom = (income * cap - existing).quantize(CENT, rounding=ROUND_DOWN)
    return AffordabilityAssessment(
        gross_monthly_income=income,
        existing_obligations=existing,
        proposed_repayment=proposed,
        debt_burden_ratio=dbr,
        max_dbr=cap,
        max_affordable_repayment=max(Decimal("0.00"), headroom),
        is_affordable=dbr <= cap,
    )
