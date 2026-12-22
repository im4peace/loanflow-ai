"""Customer Onboarding Agent: completeness validation. Deterministic; no LLM."""

from loanflow.agents.base import AgentOutcome, BaseAgent
from loanflow.agents.schemas import OnboardingInput, OnboardingResult, ValidationFinding
from loanflow.domain.enums import AgentName, EmploymentStatus


class OnboardingAgent(BaseAgent[OnboardingInput, OnboardingResult]):
    name = AgentName.ONBOARDING
    output_model = OnboardingResult
    max_retries = 0

    def summarize_input(self, application_id, inp):
        return f"application={application_id} product={inp.application.product_id}"

    def summarize_output(self, out):
        return f"complete={out.complete} missing={len(out.missing_fields)}"

    def execute(self, inp: OnboardingInput) -> AgentOutcome[OnboardingResult]:
        findings: list[ValidationFinding] = []

        def err(field: str, code: str, msg: str) -> None:
            findings.append(
                ValidationFinding(field=field, code=code, severity="error", message=msg)
            )

        a, app = inp.applicant, inp.application
        if not inp.has_credit_report:
            err("credit_report", "MISSING_CREDIT_REPORT", "No credit report on file")
        if not inp.has_income_assessment:
            err("income_assessment", "MISSING_INCOME_ASSESSMENT", "No income assessment on file")
        if a.employment_status is EmploymentStatus.SALARIED and not a.employer_name:
            err("employer_name", "MISSING_EMPLOYER", "Salaried applicants must name an employer")
        if a.employment_status in {EmploymentStatus.UNEMPLOYED} or a.gross_monthly_income <= 0:
            err("gross_monthly_income", "NO_DECLARED_INCOME", "Declared income must be positive")
        if app.product_id not in inp.known_product_ids:
            err("product_id", "UNKNOWN_PRODUCT", "Requested product does not exist")
        if a.date_of_birth.year >= inp.as_of_year:
            err("date_of_birth", "IMPLAUSIBLE_DOB", "Date of birth is implausible")
        if a.employment_status is not EmploymentStatus.SALARIED and a.employer_name:
            findings.append(
                ValidationFinding(
                    field="employer_name",
                    code="EMPLOYER_NOT_EXPECTED",
                    severity="warning",
                    message="Employer given for a non-salaried applicant",
                )
            )
        errors = [f for f in findings if f.severity == "error"]
        missing = sorted({f.field for f in errors if f.code.startswith("MISSING_")})
        return AgentOutcome(
            OnboardingResult(complete=not errors, missing_fields=missing, findings=findings)
        )
