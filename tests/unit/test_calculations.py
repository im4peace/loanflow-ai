from decimal import Decimal

import pytest

from loanflow.domain.enums import RateMethod
from loanflow.domain.errors import InvalidFinancialInputError
from loanflow.finance.calculations import (
    assess_affordability,
    debt_burden_ratio,
    monthly_repayment,
    repayment_schedule,
    total_repayment,
)


def test_reducing_known_value():
    # Independently computed: 100,000 @ 12% p.a. over 12 months -> 8884.88
    assert monthly_repayment(Decimal("100000"), Decimal("12"), 12) == Decimal("8884.88")


def test_zero_rate_is_straight_division():
    assert monthly_repayment(Decimal("12000"), Decimal("0"), 12) == Decimal("1000.00")


def test_flat_rate_known_value():
    # 60,000 @ 5% flat, 24 months: interest 6000, total 66000 -> 2750.00
    assert monthly_repayment(Decimal("60000"), Decimal("5"), 24, RateMethod.FLAT) == Decimal(
        "2750.00"
    )
    assert total_repayment(Decimal("60000"), Decimal("5"), 24, RateMethod.FLAT) == Decimal(
        "66000.00"
    )


@pytest.mark.parametrize("method", list(RateMethod))
@pytest.mark.parametrize(
    "amount,rate,months",
    [
        (Decimal("10000.00"), Decimal("7.99"), 12),
        (Decimal("33333.33"), Decimal("4.25"), 37),
        (Decimal("1.00"), Decimal("99"), 600),
        (Decimal("250000"), Decimal("0"), 7),
        (Decimal("999999.99"), Decimal("15.5"), 60),
    ],
)
def test_schedule_invariants(method, amount, rate, months):
    rows = repayment_schedule(amount, rate, months, method)
    assert len(rows) == months
    assert rows[-1].closing_balance == Decimal("0.00")
    assert sum(r.principal for r in rows) == amount
    assert all(r.payment == r.principal + r.interest for r in rows)
    # tiny principals over long tenors can round to 0.00 per row, but never go negative
    assert all(r.principal >= 0 and r.interest >= 0 and r.closing_balance >= 0 for r in rows)
    assert total_repayment(amount, rate, months, method) == sum(r.payment for r in rows)
    assert total_repayment(amount, rate, months, method) >= amount


def test_balance_monotonically_decreases():
    rows = repayment_schedule(Decimal("50000"), Decimal("9.5"), 24)
    balances = [r.closing_balance for r in rows]
    assert balances == sorted(balances, reverse=True)


def test_deterministic():
    a = repayment_schedule(Decimal("75000"), Decimal("8.25"), 36)
    assert a == repayment_schedule(Decimal("75000"), Decimal("8.25"), 36)


def test_amounts_are_decimal_two_places():
    for r in repayment_schedule(Decimal("12345.67"), Decimal("6.1"), 18):
        for v in (r.payment, r.principal, r.interest, r.closing_balance):
            assert isinstance(v, Decimal) and v == v.quantize(Decimal("0.01"))


@pytest.mark.parametrize(
    "args",
    [
        (Decimal("0"), Decimal("5"), 12),
        (Decimal("-1"), Decimal("5"), 12),
        (Decimal("1000"), Decimal("-0.1"), 12),
        (Decimal("1000"), Decimal("100.01"), 12),
        (Decimal("1000"), Decimal("5"), 0),
        (Decimal("1000"), Decimal("5"), -3),
        (Decimal("1000"), Decimal("5"), 601),
        (Decimal("1000"), Decimal("5"), 12.0),
        (Decimal("1000"), Decimal("5"), True),
        (1000.0, Decimal("5"), 12),
        (Decimal("1000"), 5.0, 12),
        ("1000", Decimal("5"), 12),
        (None, Decimal("5"), 12),
        (Decimal("NaN"), Decimal("5"), 12),
        (Decimal("Infinity"), Decimal("5"), 12),
        (Decimal("1000"), Decimal("NaN"), 12),
        (Decimal("1e12"), Decimal("5"), 12),
        (True, Decimal("5"), 12),
    ],
)
def test_invalid_loan_inputs_rejected(args):
    for fn in (monthly_repayment, repayment_schedule, total_repayment):
        with pytest.raises(InvalidFinancialInputError):
            fn(*args)


def test_invalid_input_error_is_value_error():
    with pytest.raises(ValueError):
        monthly_repayment(Decimal("-1"), Decimal("5"), 12)


def test_dbr_basic_and_boundary():
    assert debt_burden_ratio(Decimal("5000"), Decimal("10000")) == Decimal("0.5")
    assert debt_burden_ratio(Decimal("0"), Decimal("10000")) == Decimal("0")


@pytest.mark.parametrize(
    "obl,inc",
    [
        (Decimal("-1"), Decimal("100")),
        (Decimal("1"), Decimal("0")),
        (Decimal("1"), Decimal("-5")),
        (1.0, Decimal("100")),
        (Decimal("1"), Decimal("NaN")),
        (Decimal("1"), None),
    ],
)
def test_dbr_invalid(obl, inc):
    with pytest.raises(InvalidFinancialInputError):
        debt_burden_ratio(obl, inc)


def test_affordability_exactly_at_limit_passes():
    a = assess_affordability(Decimal("10000"), Decimal("2000"), Decimal("3000"), Decimal("0.50"))
    assert a.debt_burden_ratio == Decimal("0.5") and a.is_affordable
    assert a.max_affordable_repayment == Decimal("3000.00")


def test_affordability_one_cent_over_fails():
    a = assess_affordability(Decimal("10000"), Decimal("2000"), Decimal("3000.01"), Decimal("0.50"))
    assert not a.is_affordable


def test_affordability_headroom_never_negative():
    a = assess_affordability(Decimal("10000"), Decimal("9000"), Decimal("100"), Decimal("0.50"))
    assert a.max_affordable_repayment == Decimal("0.00") and not a.is_affordable


@pytest.mark.parametrize("cap", [Decimal("0"), Decimal("-0.1"), Decimal("1.01")])
def test_affordability_invalid_cap(cap):
    with pytest.raises(InvalidFinancialInputError):
        assess_affordability(Decimal("10000"), Decimal("0"), Decimal("100"), cap)


def test_affordability_negative_repayment():
    with pytest.raises(InvalidFinancialInputError):
        assess_affordability(Decimal("10000"), Decimal("0"), Decimal("-1"), Decimal("0.5"))
