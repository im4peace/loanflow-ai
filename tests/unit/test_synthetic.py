from loanflow.policy.engine import evaluate_policy
from loanflow.synthetic.generator import DEFAULT_AS_OF, generate_cases


def test_deterministic_for_seed(products):
    assert generate_cases(10, products, seed=7) == generate_cases(10, products, seed=7)


def test_different_seeds_differ(products):
    assert generate_cases(5, products, seed=1) != generate_cases(5, products, seed=2)


def test_zero_and_negative_count(products):
    assert generate_cases(0, products) == []
    import pytest

    with pytest.raises(ValueError):
        generate_cases(-1, products)


def test_all_cases_are_synthetic_and_consistent(products):
    for c in generate_cases(200, products, seed=3):
        assert c.applicant.is_synthetic and c.applicant.national_id_ref.startswith("SYN-")
        assert c.application.applicant_id == c.applicant.applicant_id
        assert c.credit_report.applicant_id == c.applicant.applicant_id
        assert c.application.product_id in products
        p = products[c.application.product_id]
        assert p.min_tenor_months <= c.application.tenor_months <= p.max_tenor_months
        assert c.application.requested_amount >= p.min_amount


def test_generated_cases_run_through_policy_without_error(products, policy):
    outcomes = set()
    for c in generate_cases(200, products, seed=11):
        ev = evaluate_policy(
            applicant=c.applicant,
            application=c.application,
            product=products[c.application.product_id],
            credit=c.credit_report,
            income=c.income_assessment,
            policy=policy,
            as_of=DEFAULT_AS_OF.date(),
        )
        outcomes.add((ev.eligible_under_policy, ev.needs_referral))
    assert len(outcomes) >= 2  # the dataset exercises more than one policy outcome
