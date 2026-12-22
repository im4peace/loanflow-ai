"""Income and Affordability Agent. ALL numbers come from loanflow.finance; the LLM is not used."""

from loanflow.agents.base import AgentOutcome, BaseAgent
from loanflow.agents.schemas import AffordabilityInput, AffordabilityResult
from loanflow.domain.enums import AgentName
from loanflow.domain.errors import InvalidFinancialInputError
from loanflow.finance.calculations import (
    assess_affordability,
    monthly_repayment,
    total_repayment,
)


class IncomeAffordabilityAgent(BaseAgent[AffordabilityInput, AffordabilityResult]):
    name = AgentName.INCOME_AFFORDABILITY
    output_model = AffordabilityResult
    max_retries = 0

    def summarize_input(self, application_id, inp):
        return f"application={application_id} product={inp.product.product_id}"

    def summarize_output(self, out):
        return f"computable={out.computable} affordable={out.is_affordable}"

    def evidence_refs(self, application_id, inp):
        refs = [
            f"application:{application_id}",
            f"product:{inp.product.product_id}",
            *inp.provenance,
        ]
        if inp.income:
            refs.append(f"income_assessment:{inp.income.applicant_id}")
        if inp.credit_report:
            refs.append(f"credit_report:{inp.credit_report.applicant_id}")
        return refs

    def execute(self, inp: AffordabilityInput) -> AgentOutcome[AffordabilityResult]:
        if inp.income_verification in {"unverified", "mismatch"}:
            return AgentOutcome(
                AffordabilityResult(computable=False, reason=f"income_{inp.income_verification}")
            )
        if inp.income is None or inp.credit_report is None:
            why = "missing_income_assessment" if inp.income is None else "missing_credit_report"
            return AgentOutcome(AffordabilityResult(computable=False, reason=why))
        a, p = inp.application, inp.product
        try:
            repayment = monthly_repayment(
                a.requested_amount, p.annual_rate_pct, a.tenor_months, p.rate_method
            )
            total = total_repayment(
                a.requested_amount, p.annual_rate_pct, a.tenor_months, p.rate_method
            )
            aff = assess_affordability(
                inp.income.verified_monthly_income,
                inp.credit_report.existing_monthly_obligations,
                repayment,
                inp.max_dbr,
            )
        except InvalidFinancialInputError as exc:
            return AgentOutcome(
                AffordabilityResult(computable=False, reason=f"invalid_input: {exc}"[:200])
            )
        return AgentOutcome(
            AffordabilityResult(
                computable=True,
                monthly_repayment=repayment,
                total_repayment=total,
                total_interest=total - a.requested_amount,
                existing_obligations=aff.existing_obligations,
                debt_burden_ratio=aff.debt_burden_ratio,
                max_dbr=aff.max_dbr,
                max_affordable_repayment=aff.max_affordable_repayment,
                is_affordable=aff.is_affordable,
            )
        )
