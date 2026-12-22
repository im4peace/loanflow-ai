"""SIMULATED digital-identity verification service.

Inspired by the ROLE that national digital-identity services play in UAE onboarding. It is not an
implementation of any real identity API and uses no real identity numbers, only ``SYN-`` references.
"""

from datetime import date, datetime, timedelta
from typing import Any, ClassVar, Literal

from pydantic import Field

from loanflow.integrations._sim import ref
from loanflow.integrations.base import Adapter, IntegrationRequest, IntegrationResponse
from loanflow.integrations.errors import IntegrationUnavailableError


class IdentityRequest(IntegrationRequest):
    full_name: str = Field(min_length=1, max_length=120)
    date_of_birth: date
    nationality: str = Field(min_length=2, max_length=60)


class IdentityResponse(IntegrationResponse):
    service: Literal["SIMULATED_IDENTITY_SERVICE"] = "SIMULATED_IDENTITY_SERVICE"
    verification_reference: str
    status: Literal["verified", "mismatch", "expired", "missing_information"]
    name_match: bool | None
    identity_expiry: date | None
    checked_at: datetime


class IdentityVerificationAdapter(Adapter[IdentityRequest, IdentityResponse]):
    name: ClassVar[str] = "identity_verification"
    request_model = IdentityRequest
    response_model = IdentityResponse
    scenarios = frozenset(
        {"identity_verified", "identity_mismatch", "expired_identity", "missing_information",
         "service_unavailable", "timeout", "invalid_response"}
    )  # fmt: skip
    default_scenario = "identity_verified"
    audit_fields = ("status",)

    def _simulate(self, request: IdentityRequest, scenario: str) -> dict[str, Any]:
        now = self.clock()
        base: dict[str, Any] = {
            "verification_reference": ref("SYN-IDV", request.applicant_ref),
            "checked_at": now.isoformat(),
        }
        if scenario == "service_unavailable":
            raise IntegrationUnavailableError("identity service unavailable (simulated)")
        if scenario == "timeout":
            self.sleep_past_timeout()
        if scenario == "invalid_response":
            return {**base, "status": "probably_fine", "name_match": "yes"}
        if scenario == "identity_mismatch":
            return {**base, "status": "mismatch", "name_match": False, "identity_expiry": None}
        if scenario == "expired_identity":
            expiry = (now - timedelta(days=30)).date()
            return {**base, "status": "expired", "name_match": True, "identity_expiry": expiry}
        if scenario == "missing_information":
            return {
                **base,
                "status": "missing_information",
                "name_match": None,
                "identity_expiry": None,
            }
        expiry = (now + timedelta(days=3 * 365)).date()
        return {**base, "status": "verified", "name_match": True, "identity_expiry": expiry}
