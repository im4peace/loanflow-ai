"""Glue between the workflow and the simulated integrations: request building and mapping of
adapter responses onto domain models. Pure functions; no I/O."""

from pydantic import BaseModel, ConfigDict

from loanflow.domain.models import Applicant, CreditReport, IncomeAssessment
from loanflow.integrations.bureau import BureauRequest, BureauResponse
from loanflow.integrations.gateway import IntegrationOutcome
from loanflow.integrations.identity import IdentityRequest
from loanflow.integrations.income import IncomeVerificationRequest, IncomeVerificationResponse
from loanflow.integrations.screening import ScreeningRequest


class VerificationEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    ok: bool
    status: str | None = None
    error_class: str | None = None
    retryable: bool = False
    attempts: int = 0
    from_cache: bool = False
    provenance: str


class VerificationSummary(BaseModel):
    """Persisted per case: statuses and references only, no personal data."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    entries: dict[str, VerificationEntry]


def entry_from(outcome: IntegrationOutcome) -> VerificationEntry:
    status = getattr(outcome.response, "status", None) if outcome.response else None
    return VerificationEntry(
        ok=outcome.ok,
        status=status,
        error_class=outcome.error_class,
        retryable=outcome.retryable,
        attempts=outcome.attempts,
        from_cache=outcome.from_cache,
        provenance=outcome.provenance,
    )


def requests_for(applicant: Applicant, corr: str):
    ref = applicant.national_id_ref
    ident = {
        "correlation_id": corr,
        "applicant_ref": ref,
        "full_name": applicant.full_name,
        "date_of_birth": applicant.date_of_birth,
        "nationality": applicant.nationality,
    }
    return {
        "identity": IdentityRequest(**ident),
        "screening": ScreeningRequest(**ident),
        "bureau": BureauRequest(correlation_id=corr, applicant_ref=ref),
        "income": IncomeVerificationRequest(
            correlation_id=corr,
            applicant_ref=ref,
            employer_name=applicant.employer_name,
            declared_monthly_income=applicant.gross_monthly_income,
        ),
    }


def credit_report_from(applicant: Applicant, r: BureauResponse) -> CreditReport:
    return CreditReport(
        applicant_id=applicant.applicant_id,
        credit_score=r.credit_score,
        existing_monthly_obligations=r.total_monthly_repayment,
        active_facilities=len(r.obligations),
        missed_payments_12m=r.missed_payments_12m,
        generated_at=r.generated_at,
    )


def income_from(
    applicant: Applicant, r: IncomeVerificationResponse, min_stable_months: int
) -> IncomeAssessment | None:
    """Only an employer-VERIFIED figure becomes an assessment. Mismatch/missing yields None."""
    if r.status != "verified" or r.verified_monthly_income is None:
        return None
    months = r.employment_months or 0
    return IncomeAssessment(
        applicant_id=applicant.applicant_id,
        verified_monthly_income=r.verified_monthly_income,
        method="employer_verified",
        income_stable=r.employer_status == "verified" and months >= min_stable_months,
        notes=f"simulated employer verification {r.verification_reference}",
    )
