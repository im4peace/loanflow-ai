"""Hash of the material facts a credit recommendation depends on.

A human approval is bound to this fingerprint; if any material input later changes, the
fingerprint changes and the approval is stale.
"""

import hashlib
import json

from loanflow.domain.models import Applicant, CreditReport, IncomeAssessment, LoanApplication


def canonical_json(obj: object) -> str:
    """Deterministic JSON: sorted keys, no whitespace, Decimals/datetimes via JSON mode dump."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def material_fingerprint(
    applicant: Applicant,
    application: LoanApplication,
    credit: CreditReport | None,
    income: IncomeAssessment | None,
) -> str:
    material = {
        "applicant_id": str(applicant.applicant_id),
        "date_of_birth": applicant.date_of_birth.isoformat(),
        "employment_status": applicant.employment_status.value,
        "gross_monthly_income": str(applicant.gross_monthly_income),
        "product_id": application.product_id,
        "requested_amount": str(application.requested_amount),
        "tenor_months": application.tenor_months,
        "credit": credit.model_dump(mode="json") if credit else None,
        "income": income.model_dump(mode="json") if income else None,
    }
    return hashlib.sha256(canonical_json(material).encode()).hexdigest()
