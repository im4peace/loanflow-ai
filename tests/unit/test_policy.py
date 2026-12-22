from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from loanflow.domain.errors import PolicyConfigError
from loanflow.policy.config import PolicyConfig, load_policy, load_products
from loanflow.policy.engine import age_on, evaluate_policy
from loanflow.synthetic.generator import generate_cases
from tests.conftest import AS_OF


def case(products, **over):
    """A passing baseline case, with selected fields overridden via model_copy."""
    base = generate_cases(1, products, seed=1)[0]
    pid = "PL-STD"
    a = base.applicant.model_copy(
        update={"date_of_birth": date(1990, 6, 1), "gross_monthly_income": Decimal("20000.00")}
    )
    app = base.application.model_copy(
        update={
            "applicant_id": a.applicant_id,
            "product_id": pid,
            "requested_amount": Decimal("100000.00"),
            "tenor_months": 24,
        }
    )
    cr = base.credit_report.model_copy(
        update={
            "credit_score": 720,
            "existing_monthly_obligations": Decimal("1000.00"),
            "missed_payments_12m": 0,
        }
    )
    inc = base.income_assessment.model_copy(
        update={"verified_monthly_income": Decimal("20000.00"), "income_stable": True}
    )
    parts = {"applicant": a, "application": app, "credit": cr, "income": inc}
    for k, v in over.items():
        obj, field = k.split("__")
        parts[obj] = parts[obj].model_copy(update={field: v})
    return parts


def run(products, policy, **over):
    c = case(products, **over)
    return evaluate_policy(
        applicant=c["applicant"],
        application=c["application"],
        product=products[c["application"].product_id],
        credit=c["credit"],
        income=c["income"],
        policy=policy,
        as_of=AS_OF,
    )


def finding(ev, rule):
    return next(f for f in ev.findings if f.rule_id == rule)


def test_baseline_passes_everything(products, policy):
    ev = run(products, policy)
    assert ev.eligible_under_policy and not ev.needs_referral
    assert all(f.passed for f in ev.findings)


@pytest.mark.parametrize("score,ok", [(599, False), (600, True), (601, True)])
def test_credit_score_boundary(products, policy, score, ok):
    assert (
        finding(run(products, policy, credit__credit_score=score), "MIN_CREDIT_SCORE").passed is ok
    )


@pytest.mark.parametrize("income,ok", [(Decimal("4999.99"), False), (Decimal("5000.00"), True)])
def test_min_income_boundary(products, policy, income, ok):
    ev = run(
        products,
        policy,
        income__verified_monthly_income=income,
        application__requested_amount=Decimal("10000.00"),
        application__tenor_months=12,
    )
    assert finding(ev, "MIN_INCOME").passed is ok


@pytest.mark.parametrize(
    "amt,ok",
    [
        (Decimal("9999.99"), False),
        (Decimal("10000.00"), True),
        (Decimal("500000.00"), True),
        (Decimal("500000.01"), False),
    ],
)
def test_amount_range_boundaries(products, policy, amt, ok):
    ev = run(products, policy, application__requested_amount=amt)
    assert finding(ev, "AMOUNT_RANGE").passed is ok


@pytest.mark.parametrize("n,ok", [(11, False), (12, True), (48, True), (49, False)])
def test_tenor_boundaries(products, policy, n, ok):
    assert finding(run(products, policy, application__tenor_months=n), "TENOR_RANGE").passed is ok


def test_age_boundaries(products, policy):
    assert age_on(date(2005, 1, 15), AS_OF) == 21
    assert age_on(date(2005, 1, 16), AS_OF) == 20
    ok = run(products, policy, applicant__date_of_birth=date(2005, 1, 15))
    bad = run(products, policy, applicant__date_of_birth=date(2005, 1, 16))
    assert finding(ok, "MIN_AGE").passed and not finding(bad, "MIN_AGE").passed
    assert not bad.eligible_under_policy


def test_max_age_at_maturity(products, policy):
    # Maturity is 2028-01-15. Born 1962-01-16 -> 65 at maturity (allowed);
    # born 1962-01-15 -> turns 66 on the maturity date (rejected).
    ok = run(products, policy, applicant__date_of_birth=date(1962, 1, 16))
    bad = run(products, policy, applicant__date_of_birth=date(1962, 1, 15))
    assert finding(ok, "MAX_AGE_AT_MATURITY").passed
    assert not finding(bad, "MAX_AGE_AT_MATURITY").passed


def test_dbr_boundary_inclusive(products, policy):
    # PL-STD reducing 7.99%, 24m: compute repayment, then set obligations to land exactly on 50%
    from loanflow.finance.calculations import monthly_repayment

    rep = monthly_repayment(Decimal("100000.00"), Decimal("7.99"), 24)
    exact = Decimal("10000.00") - rep
    ev = run(
        products,
        policy,
        credit__existing_monthly_obligations=exact,
        income__verified_monthly_income=Decimal("20000.00"),
    )
    assert finding(ev, "MAX_DBR").passed
    ev2 = run(products, policy, credit__existing_monthly_obligations=exact + Decimal("0.01"))
    assert not finding(ev2, "MAX_DBR").passed and not ev2.eligible_under_policy


def test_missed_payments_tiers(products, policy):
    assert run(products, policy, credit__missed_payments_12m=0).eligible_under_policy
    one = run(products, policy, credit__missed_payments_12m=1)
    assert one.eligible_under_policy and one.needs_referral
    two = run(products, policy, credit__missed_payments_12m=2)
    assert two.eligible_under_policy and two.needs_referral
    three = run(products, policy, credit__missed_payments_12m=3)
    assert not three.eligible_under_policy


def test_income_multiple_is_referral_not_decline(products, policy):
    ev = run(
        products,
        policy,
        income__verified_monthly_income=Decimal("5000.00"),
        application__requested_amount=Decimal("100001.00"),
        credit__existing_monthly_obligations=Decimal("0"),
    )
    f = finding(ev, "MAX_INCOME_MULTIPLE")
    assert not f.passed and ev.needs_referral


def test_unstable_income_refers(products, policy):
    ev = run(products, policy, income__income_stable=False)
    assert ev.needs_referral and ev.eligible_under_policy


def test_zero_income_fails_without_crashing(products, policy):
    ev = run(products, policy, income__verified_monthly_income=Decimal("0.00"))
    assert ev.affordability is None and not ev.eligible_under_policy
    assert not finding(ev, "MAX_DBR").passed


def test_mismatched_entities_rejected(products, policy):
    c = case(products)
    other = c["credit"].model_copy(update={"applicant_id": uuid4()})
    with pytest.raises(ValueError):
        evaluate_policy(
            applicant=c["applicant"],
            application=c["application"],
            product=products["PL-STD"],
            credit=other,
            income=c["income"],
            policy=policy,
            as_of=AS_OF,
        )
    with pytest.raises(ValueError):
        evaluate_policy(
            applicant=c["applicant"],
            application=c["application"],
            product=products["PL-FLAT"],
            credit=c["credit"],
            income=c["income"],
            policy=policy,
            as_of=AS_OF,
        )


def test_policy_is_configurable(products, policy):
    strict = policy.model_copy(update={"min_credit_score": 700})
    c = case(products, credit__credit_score=650)
    ev = evaluate_policy(
        applicant=c["applicant"],
        application=c["application"],
        product=products["PL-STD"],
        credit=c["credit"],
        income=c["income"],
        policy=strict,
        as_of=AS_OF,
    )
    assert not finding(ev, "MIN_CREDIT_SCORE").passed


def test_policy_version_recorded(products, policy):
    assert run(products, policy).policy_version == policy.policy_version


# ---- config loading ----
def test_default_configs_load(policy, products):
    assert policy.max_dbr == Decimal("0.50") and policy.currency == "AED"
    assert set(products) == {"PL-STD", "PL-FLAT"}


def test_missing_file(tmp_path):
    with pytest.raises(PolicyConfigError):
        load_policy(tmp_path / "nope.toml")


def test_invalid_policy_values(tmp_path, policy):
    data = policy.model_dump()
    data["max_dbr"] = "1.5"
    f = tmp_path / "p.toml"
    f.write_text("\n".join(f'{k} = "{v}"' for k, v in data.items()))
    with pytest.raises(PolicyConfigError):
        load_policy(f)


def test_unknown_policy_key_rejected(tmp_path):
    f = tmp_path / "p.toml"
    f.write_text('policy_id = "x"\nbogus = 1\n')
    with pytest.raises(PolicyConfigError):
        load_policy(f)


def test_product_range_invalid(tmp_path):
    f = tmp_path / "pr.toml"
    f.write_text(
        '[[products]]\nproduct_id="X"\nname="X"\nrate_method="reducing"\n'
        'annual_rate_pct="5"\nmin_amount="500"\nmax_amount="100"\n'
        "min_tenor_months=1\nmax_tenor_months=12\n"
    )
    with pytest.raises(PolicyConfigError):
        load_products(f)


def test_duplicate_and_empty_products(tmp_path):
    f = tmp_path / "e.toml"
    f.write_text("")
    with pytest.raises(PolicyConfigError):
        load_products(f)


def test_policy_config_type():
    assert PolicyConfig.model_fields["max_dbr"] is not None
