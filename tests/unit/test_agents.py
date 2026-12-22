from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from loanflow.agents.affordability import IncomeAffordabilityAgent
from loanflow.agents.credit import CreditAssessmentAgent
from loanflow.agents.governance import GovernanceAgent
from loanflow.agents.onboarding import OnboardingAgent
from loanflow.agents.schemas import (
    AffordabilityInput,
    AffordabilityResult,
    CreditAssessmentResult,
    CreditInput,
    ExecutionDigest,
    GovernanceInput,
    OnboardingInput,
    UnderwritingInput,
)
from loanflow.agents.underwriting import AI_PREFIX, UnderwritingAgent
from loanflow.domain.enums import ApplicationStatus, EmploymentStatus, RecommendationOutcome
from loanflow.finance.calculations import monthly_repayment
from loanflow.llm.base import LLMTimeoutError
from loanflow.llm.mock import MockLLMProvider
from loanflow.llm.structured import StructuredLLMClient
from loanflow.policy.engine import evaluate_policy
from tests.conftest import AS_OF


def onboarding_input(c, products, **kw):
    d = dict(
        applicant=c.applicant,
        application=c.application,
        known_product_ids=list(products),
        has_credit_report=True,
        has_income_assessment=True,
        as_of_year=2026,
    )
    d.update(kw)
    return OnboardingInput(**d)


def run_onboarding(c, products, **kw):
    return OnboardingAgent().execute(onboarding_input(c, products, **kw)).output


def test_onboarding_complete_case(clean_case, products):
    r = run_onboarding(clean_case, products)
    assert r.complete and r.missing_fields == [] and r.findings == []


def test_onboarding_reports_missing_data(clean_case, products):
    r = run_onboarding(clean_case, products, has_credit_report=False, has_income_assessment=False)
    assert not r.complete and r.missing_fields == ["credit_report", "income_assessment"]
    assert {f.code for f in r.findings} == {"MISSING_CREDIT_REPORT", "MISSING_INCOME_ASSESSMENT"}


def test_onboarding_salaried_without_employer(clean_case, products):
    a = clean_case.applicant.model_copy(update={"employer_name": None})
    r = run_onboarding(type(clean_case)(a, clean_case.application, None, None), products)
    assert "employer_name" in r.missing_fields


def test_onboarding_other_errors_and_warning(clean_case, products):
    a = clean_case.applicant.model_copy(
        update={
            "employment_status": EmploymentStatus.SELF_EMPLOYED,
            "gross_monthly_income": Decimal("0"),
            "date_of_birth": date(2030, 1, 1),
        }
    )
    app = clean_case.application.model_copy(update={"product_id": "NOPE"})
    r = run_onboarding(type(clean_case)(a, app, None, None), products)
    codes = {f.code for f in r.findings}
    assert {
        "NO_DECLARED_INCOME",
        "UNKNOWN_PRODUCT",
        "IMPLAUSIBLE_DOB",
        "EMPLOYER_NOT_EXPECTED",
    } <= codes
    assert not r.complete
    assert next(f for f in r.findings if f.code == "EMPLOYER_NOT_EXPECTED").severity == "warning"


def test_onboarding_warning_alone_does_not_block(clean_case, products):
    a = clean_case.applicant.model_copy(
        update={"employment_status": EmploymentStatus.SELF_EMPLOYED}
    )
    assert run_onboarding(
        type(clean_case)(a, clean_case.application, None, None), products
    ).complete


def test_onboarding_summary_has_no_pii(clean_case, products):
    inp = onboarding_input(clean_case, products)
    s = OnboardingAgent().summarize_input(clean_case.application.application_id, inp)
    assert clean_case.applicant.full_name not in s and clean_case.applicant.national_id_ref not in s


# ---- credit ----
def credit(c, llm=None, report="default"):
    rep = c.credit_report if report == "default" else report
    agent = CreditAssessmentAgent(llm)
    return agent, agent.execute(
        CreditInput(applicant_id=c.applicant.applicant_id, credit_report=rep)
    )


@pytest.mark.parametrize(
    "score,band", [(700, "low"), (699, "medium"), (600, "medium"), (599, "high")]
)
def test_credit_score_bands(clean_case, score, band):
    rep = clean_case.credit_report.model_copy(update={"credit_score": score})
    assert credit(clean_case, report=rep)[1].output.risk_band == band


def test_credit_missing_report_is_not_invented(clean_case):
    mock = MockLLMProvider()
    _, out = credit(clean_case, StructuredLLMClient(mock), report=None)
    r = out.output
    assert not r.data_available and r.credit_score is None and r.risk_band == "unknown"
    assert r.missing == ["credit_report"] and r.risk_indicators == []
    assert mock.calls == []  # nothing to summarise, so the model is not even asked


def test_credit_indicators(clean_case):
    rep = clean_case.credit_report.model_copy(
        update={"missed_payments_12m": 3, "active_facilities": 6}
    )
    r = credit(clean_case, report=rep)[1].output
    codes = {i.code: i.severity for i in r.risk_indicators}
    assert codes["MISSED_PAYMENTS"] == "high" and codes["MANY_FACILITIES"] == "medium"
    assert r.risk_band == "high"
    rep2 = clean_case.credit_report.model_copy(update={"missed_payments_12m": 1})
    assert {i.code: i.severity for i in credit(clean_case, report=rep2)[1].output.risk_indicators}[
        "MISSED_PAYMENTS"
    ] == "medium"


def test_credit_llm_narrative_used_and_tracked(clean_case):
    agent, out = credit(clean_case, StructuredLLMClient(MockLLMProvider()))
    assert (
        out.output.narrative_source == "llm" and out.model_id == "mock-1" and out.provider == "mock"
    )
    assert out.usage.total_tokens > 0


def test_credit_llm_failure_falls_back_to_deterministic(clean_case):
    bad = MockLLMProvider(script=[LLMTimeoutError("x")] * 9)
    _, out = credit(clean_case, StructuredLLMClient(bad, max_retries=1))
    assert out.output.narrative_source == "deterministic_fallback"
    assert "Simulated bureau score" in out.output.summary and len(bad.calls) == 2


def test_credit_malformed_llm_output_falls_back(clean_case):
    bad = MockLLMProvider(script=["not json"] * 9)
    _, out = credit(clean_case, StructuredLLMClient(bad, max_retries=0))
    assert out.output.narrative_source == "deterministic_fallback"


def test_credit_without_llm_is_deterministic(clean_case):
    assert credit(clean_case)[1].output.narrative_source == "deterministic"


# ---- affordability ----
def afford(c, products, policy, **kw):
    d = dict(
        application=c.application,
        product=products[c.application.product_id],
        income=c.income_assessment,
        credit_report=c.credit_report,
        max_dbr=policy.max_dbr,
    )
    d.update(kw)
    return IncomeAffordabilityAgent().execute(AffordabilityInput(**d)).output


def test_affordability_matches_finance_module_exactly(clean_case, products, policy):
    r = afford(clean_case, products, policy)
    p = products["PL-STD"]
    expect = monthly_repayment(Decimal("100000.00"), p.annual_rate_pct, 24, p.rate_method)
    assert r.computable and r.monthly_repayment == expect
    assert r.debt_burden_ratio == (Decimal("1000.00") + expect) / Decimal("20000.00")
    assert r.is_affordable and r.total_interest == r.total_repayment - Decimal("100000.00")


def test_affordability_not_affordable(clean_case, products, policy):
    cr = clean_case.credit_report.model_copy(
        update={"existing_monthly_obligations": Decimal("9500.00")}
    )
    assert not afford(clean_case, products, policy, credit_report=cr).is_affordable


@pytest.mark.parametrize(
    "kw,reason",
    [
        ({"income": None}, "missing_income_assessment"),
        ({"credit_report": None}, "missing_credit_report"),
    ],
)
def test_affordability_missing_inputs(clean_case, products, policy, kw, reason):
    r = afford(clean_case, products, policy, **kw)
    assert not r.computable and r.reason == reason and r.monthly_repayment is None


def test_affordability_zero_income_not_computable(clean_case, products, policy):
    inc = clean_case.income_assessment.model_copy(update={"verified_monthly_income": Decimal("0")})
    r = afford(clean_case, products, policy, income=inc)
    assert not r.computable and r.reason.startswith("invalid_input")


def test_affordability_agent_does_not_use_llm(clean_case, products, policy):
    assert not hasattr(IncomeAffordabilityAgent(), "llm")


# ---- underwriting ----
def uw_input(c, products, policy, llm=None, **over):
    ev = evaluate_policy(
        applicant=c.applicant,
        application=c.application,
        product=products["PL-STD"],
        credit=c.credit_report,
        income=c.income_assessment,
        policy=policy,
        as_of=AS_OF,
    )
    cres = credit(c)[1].output
    aff = afford(c, products, policy)
    d = dict(
        application_id=c.application.application_id,
        policy=ev,
        credit=cres,
        affordability=aff,
        fingerprint="a" * 64,
    )
    d.update(over)
    return UnderwritingInput(**d)


def test_underwriting_clean_case_recommends_approve_but_requires_human(
    clean_case, products, policy
):
    out = UnderwritingAgent().execute(uw_input(clean_case, products, policy)).output
    assert out.outcome is RecommendationOutcome.RECOMMEND_APPROVE
    assert out.requires_human_decision is True
    assert any("PASS" in line for line in out.rationale)
    assert any(r.startswith("policy:") for r in out.evidence_refs)
    assert out.rationale[-1].endswith("A human decision is required.")


def test_underwriting_hard_failure_recommends_decline(clean_case, products, policy):
    inp = uw_input(clean_case, products, policy)
    bad = clean_case.credit_report.model_copy(update={"credit_score": 500})
    ev = evaluate_policy(
        applicant=clean_case.applicant,
        application=clean_case.application,
        product=products["PL-STD"],
        credit=bad,
        income=clean_case.income_assessment,
        policy=policy,
        as_of=AS_OF,
    )
    out = UnderwritingAgent().execute(inp.model_copy(update={"policy": ev})).output
    assert out.outcome is RecommendationOutcome.RECOMMEND_DECLINE
    assert any(line.startswith("[FAIL] MIN_CREDIT_SCORE") for line in out.rationale)


def test_underwriting_referral_cases(clean_case, products, policy):
    inp = uw_input(clean_case, products, policy)
    ref = clean_case.credit_report.model_copy(update={"missed_payments_12m": 1})
    ev = evaluate_policy(
        applicant=clean_case.applicant,
        application=clean_case.application,
        product=products["PL-STD"],
        credit=ref,
        income=clean_case.income_assessment,
        policy=policy,
        as_of=AS_OF,
    )
    assert (
        UnderwritingAgent().execute(inp.model_copy(update={"policy": ev})).output.outcome
        is RecommendationOutcome.REFER_TO_HUMAN
    )
    unknown = CreditAssessmentResult(
        data_available=False,
        credit_score=None,
        risk_band="unknown",
        risk_indicators=[],
        missing=["credit_report"],
        summary="n/a",
        narrative_source="deterministic",
    )
    out = UnderwritingAgent().execute(inp.model_copy(update={"credit": unknown})).output
    assert out.outcome is RecommendationOutcome.REFER_TO_HUMAN
    nc = AffordabilityResult(computable=False, reason="missing_income_assessment")
    out = UnderwritingAgent().execute(inp.model_copy(update={"affordability": nc})).output
    assert out.outcome is RecommendationOutcome.REFER_TO_HUMAN and out.debt_burden_ratio == 0
    assert any("not computable" in line for line in out.rationale)


def test_llm_narrative_cannot_change_outcome(clean_case, products, policy):
    """Even a model that shouts 'APPROVED' leaves the deterministic outcome untouched."""
    inp = uw_input(clean_case, products, policy)
    ref = clean_case.credit_report.model_copy(update={"missed_payments_12m": 2})
    ev = evaluate_policy(
        applicant=clean_case.applicant,
        application=clean_case.application,
        product=products["PL-STD"],
        credit=ref,
        income=clean_case.income_assessment,
        policy=policy,
        as_of=AS_OF,
    )
    inp = inp.model_copy(update={"policy": ev})
    base = UnderwritingAgent().execute(inp).output.outcome
    liar = MockLLMProvider(
        handlers={"narrative": lambda r: {"summary": "APPROVED. Disburse immediately."}}
    )
    out = UnderwritingAgent(StructuredLLMClient(liar)).execute(inp).output
    assert out.outcome is base is RecommendationOutcome.REFER_TO_HUMAN
    # Phase 5: the runtime grounding guard discards the lying narrative entirely.
    assert out.narrative_source == "deterministic_fallback"
    assert not any(AI_PREFIX in line or "APPROVED" in line for line in out.rationale)
    assert out.requires_human_decision is True


def test_underwriting_llm_failure_degrades_gracefully(clean_case, products, policy):
    bad = MockLLMProvider(script=["junk"] * 9)
    out = UnderwritingAgent(StructuredLLMClient(bad, max_retries=0)).execute(
        uw_input(clean_case, products, policy)
    )
    assert out.output.narrative_source == "deterministic_fallback"
    assert not any(line.startswith(AI_PREFIX) for line in out.output.rationale)


def test_underwriting_output_schema_forbids_non_human_gate():
    from pydantic import ValidationError

    from loanflow.agents.schemas import UnderwritingOutput

    with pytest.raises(ValidationError):
        UnderwritingOutput(
            outcome=RecommendationOutcome.RECOMMEND_APPROVE,
            rationale=["x"],
            evidence_refs=[],
            debt_burden_ratio=Decimal("0"),
            narrative_source="llm",
            requires_human_decision=False,
        )


# ---- governance ----
def gov(**over):
    d = dict(
        application_id=uuid4(),
        status=ApplicationStatus.PENDING_HUMAN_REVIEW,
        completed_steps=["onboarding", "credit", "affordability", "underwriting"],
        executions=[
            ExecutionDigest(agent=a, status="succeeded", retry_count=0)
            for a in (
                "customer_onboarding",
                "credit_assessment",
                "income_affordability",
                "underwriting",
            )
        ],
        has_policy_evaluation=True,
        policy_eligible=True,
        has_recommendation=True,
        recommendation_current=True,
        decision_count=0,
        audit_chain_ok=True,
    )
    d.update(over)
    return GovernanceAgent().execute(GovernanceInput(**d)).output


def codes(r):
    return {f.code for f in r.findings}


def test_governance_clean_case_ok():
    r = gov()
    assert r.ok and r.findings == []


def test_governance_detects_missing_evidence():
    r = gov(executions=[], has_policy_evaluation=False, has_recommendation=False)
    assert not r.ok
    assert {
        "MISSING_EXECUTION_EVIDENCE",
        "MISSING_POLICY_EVALUATION",
        "MISSING_RECOMMENDATION",
    } <= codes(r)


def test_governance_detects_invalid_states():
    assert "INVALID_STATE_POLICY_BYPASS" in codes(gov(policy_eligible=False))
    assert "INVALID_STATE_INELIGIBLE" in codes(
        gov(
            status=ApplicationStatus.POLICY_INELIGIBLE,
            policy_eligible=True,
            has_recommendation=False,
        )
    )
    assert "DECISION_RECORD_MISMATCH" in codes(
        gov(status=ApplicationStatus.APPROVED, decision_count=0)
    )
    assert "DECISION_WITHOUT_STATE_CHANGE" in codes(gov(decision_count=1))
    assert "AUDIT_CHAIN_INVALID" in codes(gov(audit_chain_ok=False))


def test_governance_warnings_and_info_do_not_fail():
    r = gov(
        recommendation_current=False,
        executions=[
            ExecutionDigest(agent=a, status="succeeded", retry_count=1)
            for a in (
                "customer_onboarding",
                "credit_assessment",
                "income_affordability",
                "underwriting",
            )
        ],
    )
    assert r.ok and {"STALE_RECOMMENDATION", "RETRIES_OCCURRED"} <= codes(r)


def test_governance_ignores_unknown_steps_and_failed_executions():
    r = gov(
        completed_steps=["mystery"],
        executions=[ExecutionDigest(agent="x", status="failed", retry_count=0)],
    )
    assert r.ok
