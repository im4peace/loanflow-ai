"""SIMULATED sanctions / watchlist screening.

Uses NO real screening lists. Outcomes come only from configured synthetic scenarios, so a
"match" never refers to a real person or entity.
"""

from datetime import date, datetime
from typing import Any, ClassVar, Literal

from pydantic import Field

from loanflow.integrations._sim import ref
from loanflow.integrations.base import Adapter, IntegrationRequest, IntegrationResponse
from loanflow.integrations.errors import IntegrationUnavailableError


class ScreeningRequest(IntegrationRequest):
    full_name: str = Field(min_length=1, max_length=120)
    date_of_birth: date
    nationality: str = Field(min_length=2, max_length=60)


class ScreeningResponse(IntegrationResponse):
    service: Literal["SIMULATED_SCREENING_SERVICE"] = "SIMULATED_SCREENING_SERVICE"
    screening_reference: str
    status: Literal["clear", "potential_match", "confirmed_block", "insufficient_information"]
    list_version: Literal["SYNTHETIC-LIST-DEMO"] = "SYNTHETIC-LIST-DEMO"
    match_reference: str | None = None
    screened_at: datetime


class ScreeningAdapter(Adapter[ScreeningRequest, ScreeningResponse]):
    name: ClassVar[str] = "sanctions_screening"
    request_model = ScreeningRequest
    response_model = ScreeningResponse
    scenarios = frozenset(
        {"clear", "potential_match", "confirmed_block", "screening_unavailable",
         "insufficient_information", "timeout", "invalid_response"}
    )  # fmt: skip
    default_scenario = "clear"
    audit_fields = ("status",)

    def _simulate(self, request: ScreeningRequest, scenario: str) -> dict[str, Any]:
        base: dict[str, Any] = {
            "screening_reference": ref("SYN-SCR", request.applicant_ref),
            "screened_at": self.clock().isoformat(),
        }
        if scenario == "screening_unavailable":
            raise IntegrationUnavailableError("screening unavailable (simulated)")
        if scenario == "timeout":
            self.sleep_past_timeout()
        if scenario == "invalid_response":
            return {**base, "status": 42}
        if scenario == "potential_match":
            return {
                **base,
                "status": "potential_match",
                "match_reference": ref("SYN-HIT", request.applicant_ref),
            }
        if scenario == "confirmed_block":
            return {
                **base,
                "status": "confirmed_block",
                "match_reference": ref("SYN-BLK", request.applicant_ref),
            }
        if scenario == "insufficient_information":
            return {**base, "status": "insufficient_information"}
        return {**base, "status": "clear"}
