"""SIMULATED employer and salary verification service (synthetic employers only)."""

from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar, Literal

from pydantic import Field

from loanflow.domain.models import NonNegMoney
from loanflow.integrations._sim import ref
from loanflow.integrations.base import Adapter, IntegrationRequest, IntegrationResponse
from loanflow.integrations.errors import IntegrationUnavailableError


class IncomeVerificationRequest(IntegrationRequest):
    employer_name: str | None = Field(default=None, max_length=120)
    declared_monthly_income: NonNegMoney


class IncomeVerificationResponse(IntegrationResponse):
    service: Literal["SIMULATED_EMPLOYER_VERIFICATION"] = "SIMULATED_EMPLOYER_VERIFICATION"
    verification_reference: str
    status: Literal["verified", "mismatch", "missing_information"]
    employer_status: Literal["verified", "unverified", "not_found"]
    verified_monthly_income: NonNegMoney | None
    employment_months: int | None = Field(default=None, ge=0)
    checked_at: datetime


class IncomeVerificationAdapter(Adapter[IncomeVerificationRequest, IncomeVerificationResponse]):
    name: ClassVar[str] = "income_verification"
    request_model = IncomeVerificationRequest
    response_model = IncomeVerificationResponse
    scenarios = frozenset(
        {"income_verified", "income_mismatch", "employer_unverified", "missing_information",
         "timeout", "service_unavailable", "invalid_response"}
    )  # fmt: skip
    default_scenario = "income_verified"
    audit_fields = ("status", "employer_status")

    def _simulate(self, request: IncomeVerificationRequest, scenario: str) -> dict[str, Any]:
        base: dict[str, Any] = {
            "verification_reference": ref("SYN-INC", request.applicant_ref),
            "checked_at": self.clock().isoformat(),
        }
        if scenario == "service_unavailable":
            raise IntegrationUnavailableError("employer verification unavailable (simulated)")
        if scenario == "timeout":
            self.sleep_past_timeout()
        if scenario == "invalid_response":
            return {
                **base,
                "status": "verified",
                "employer_status": "verified",
                "verified_monthly_income": "lots",
            }
        declared = request.declared_monthly_income
        if scenario == "income_mismatch":
            low = (declared * Decimal("0.6")).quantize(Decimal("0.01"))
            return {**base, "status": "mismatch", "employer_status": "verified",
                    "verified_monthly_income": str(low), "employment_months": 36}  # fmt: skip
        if scenario == "employer_unverified":
            return {**base, "status": "missing_information", "employer_status": "unverified",
                    "verified_monthly_income": None, "employment_months": None}  # fmt: skip
        if scenario == "missing_information":
            return {**base, "status": "missing_information", "employer_status": "not_found",
                    "verified_monthly_income": None, "employment_months": None}  # fmt: skip
        return {**base, "status": "verified", "employer_status": "verified",
                "verified_monthly_income": str(declared), "employment_months": 48}  # fmt: skip
