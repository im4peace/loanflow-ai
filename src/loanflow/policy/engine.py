"""Deterministic policy evaluation. Produces findings; never makes a credit decision."""

from datetime import date

from pydantic import BaseModel, ConfigDict

from loanflow.domain.enums import PolicySeverity
from loanflow.domain.models import (
    Applicant,
    CreditReport,
    IncomeAssessment,
    LoanApplication,
    LoanProduct,
)
from loanflow.finance.calculations import (
    AffordabilityAssessment,
    assess_affordability,
    monthly_repayment,
)
from loanflow.policy.config import PolicyConfig


class PolicyFinding(BaseModel):
    model_config = ConfigDict(frozen=True)

    rule_id: str
    passed: bool
    severity: PolicySeverity
    message: str
    actual: str
    limit: str


class PolicyEvaluation(BaseModel):
    model_config = ConfigDict(frozen=True)

    policy_version: str
    findings: list[PolicyFinding]
    affordability: AffordabilityAssessment | None

    @property
    def hard_failures(self) -> list[PolicyFinding]:
        return [f for f in self.findings if not f.passed and f.severity is PolicySeverity.HARD]

    @property
    def referrals(self) -> list[PolicyFinding]:
        return [f for f in self.findings if not f.passed and f.severity is PolicySeverity.REFER]

    @property
    def eligible_under_policy(self) -> bool:
        """True when no hard rule fails. This is NOT an approval."""
        return not self.hard_failures

    @property
    def needs_referral(self) -> bool:
        return bool(self.referrals)


def age_on(dob: date, on: date) -> int:
    return on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


def _add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    for day in (d.day, 28):  # clamp e.g. 31 Jan + 1 month
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise AssertionError("unreachable")


def evaluate_policy(
    *,
    applicant: Applicant,
    application: LoanApplication,
    product: LoanProduct,
    credit: CreditReport,
    income: IncomeAssessment,
    policy: PolicyConfig,
    as_of: date,
) -> PolicyEvaluation:
    if application.applicant_id != applicant.applicant_id:
        raise ValueError("application does not belong to applicant")
    if (
        credit.applicant_id != applicant.applicant_id
        or income.applicant_id != applicant.applicant_id
    ):
        raise ValueError("credit report / income assessment belong to a different applicant")
    if application.product_id != product.product_id:
        raise ValueError("application product does not match product")

    findings: list[PolicyFinding] = []
    hard, refer = PolicySeverity.HARD, PolicySeverity.REFER

    def add(rule: str, ok: bool, sev: PolicySeverity, msg: str, actual: object, limit: object):
        findings.append(
            PolicyFinding(
                rule_id=rule,
                passed=ok,
                severity=sev,
                message=msg,
                actual=str(actual),
                limit=str(limit),
            )
        )

    amt, n = application.requested_amount, application.tenor_months
    add(
        "AMOUNT_RANGE",
        product.min_amount <= amt <= product.max_amount,
        hard,
        "Requested amount within product range",
        amt,
        f"{product.min_amount}-{product.max_amount}",
    )
    add(
        "TENOR_RANGE",
        product.min_tenor_months <= n <= product.max_tenor_months,
        hard,
        "Tenor within product range",
        n,
        f"{product.min_tenor_months}-{product.max_tenor_months}",
    )

    age = age_on(applicant.date_of_birth, as_of)
    add(
        "MIN_AGE",
        age >= policy.min_age_years,
        hard,
        "Applicant meets minimum age",
        age,
        f">={policy.min_age_years}",
    )
    maturity_age = age_on(applicant.date_of_birth, _add_months(as_of, n))
    add(
        "MAX_AGE_AT_MATURITY",
        maturity_age <= policy.max_age_at_maturity_years,
        hard,
        "Applicant within maximum age at loan maturity",
        maturity_age,
        f"<={policy.max_age_at_maturity_years}",
    )

    verified = income.verified_monthly_income
    add(
        "MIN_INCOME",
        verified >= policy.min_monthly_income,
        hard,
        "Verified monthly income meets minimum",
        verified,
        f">={policy.min_monthly_income}",
    )
    add(
        "INCOME_STABLE",
        income.income_stable,
        refer,
        "Income assessed as stable",
        income.income_stable,
        True,
    )

    add(
        "MIN_CREDIT_SCORE",
        credit.credit_score >= policy.min_credit_score,
        hard,
        "Simulated credit score meets minimum",
        credit.credit_score,
        f">={policy.min_credit_score}",
    )
    missed = credit.missed_payments_12m
    add(
        "MAX_MISSED_PAYMENTS",
        missed <= policy.max_missed_payments_12m,
        hard,
        "Missed payments in last 12 months within limit",
        missed,
        f"<={policy.max_missed_payments_12m}",
    )
    add(
        "MISSED_PAYMENT_REFERRAL",
        missed < policy.refer_missed_payments_12m,
        refer,
        "Missed payments below referral threshold",
        missed,
        f"<{policy.refer_missed_payments_12m}",
    )

    cap = policy.max_income_multiple * verified
    add(
        "MAX_INCOME_MULTIPLE",
        amt <= cap,
        refer,
        "Requested amount within income multiple",
        amt,
        f"<={cap}",
    )

    affordability = None
    if verified > 0:
        repayment = monthly_repayment(amt, product.annual_rate_pct, n, product.rate_method)
        affordability = assess_affordability(
            verified, credit.existing_monthly_obligations, repayment, policy.max_dbr
        )
        add(
            "MAX_DBR",
            affordability.is_affordable,
            hard,
            "Debt burden ratio within limit",
            f"{affordability.debt_burden_ratio:.4f}",
            f"<={policy.max_dbr}",
        )
    else:
        add(
            "MAX_DBR",
            False,
            hard,
            "Debt burden ratio cannot be computed without income",
            "n/a",
            f"<={policy.max_dbr}",
        )

    return PolicyEvaluation(
        policy_version=policy.policy_version, findings=findings, affordability=affordability
    )


__all__ = ["PolicyEvaluation", "PolicyFinding", "age_on", "evaluate_policy"]
