"""SIMULATED AECB-style credit bureau.

NOT an official AECB API implementation and NOT an actual scoring model. Scores and obligations are
synthetic values from configured profiles; "AECB-style" describes only the kind of data returned.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from loanflow.domain.models import NonNegMoney
from loanflow.integrations._sim import ref
from loanflow.integrations.base import Adapter, IntegrationRequest, IntegrationResponse
from loanflow.integrations.errors import IntegrationUnavailableError

DISCLAIMER = "SYNTHETIC DATA: not an official AECB API and not a real scoring model"


class BureauRequest(IntegrationRequest):
    consent_reference: str = "SYN-CONSENT"


class BureauObligation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    product_type: str
    outstanding_balance: NonNegMoney
    monthly_repayment: NonNegMoney


class BureauResponse(IntegrationResponse):
    service: Literal["SIMULATED_CREDIT_BUREAU"] = "SIMULATED_CREDIT_BUREAU"
    disclaimer: str = DISCLAIMER
    bureau_reference: str
    credit_score: int = Field(ge=300, le=900)
    obligations: list[BureauObligation]
    total_outstanding_balance: NonNegMoney
    total_monthly_repayment: NonNegMoney
    missed_payments_12m: int = Field(ge=0)
    max_days_past_due: int = Field(ge=0)
    enquiries_6m: int = Field(ge=0)
    generated_at: datetime

    def consistency_issues(self) -> list[str]:
        """Internal contradictions that make the report unreliable. Empty means consistent."""
        issues = []
        if (
            sum((o.outstanding_balance for o in self.obligations), Decimal("0"))
            != self.total_outstanding_balance
        ):
            issues.append("TOTAL_BALANCE_MISMATCH")
        if (
            sum((o.monthly_repayment for o in self.obligations), Decimal("0"))
            != self.total_monthly_repayment
        ):
            issues.append("TOTAL_REPAYMENT_MISMATCH")
        if self.max_days_past_due > 0 and self.missed_payments_12m == 0:
            issues.append("DELINQUENCY_WITHOUT_MISSED_PAYMENTS")
        if self.missed_payments_12m > 0 and self.max_days_past_due == 0:
            issues.append("MISSED_PAYMENTS_WITHOUT_DELINQUENCY")
        return issues


class BureauProfile(BaseModel):
    """Synthetic data a scenario can play back for a subject."""

    model_config = ConfigDict(frozen=True)

    credit_score: int = 720
    obligations: tuple[BureauObligation, ...] = (
        BureauObligation(
            product_type="personal_loan",
            outstanding_balance=Decimal("20000.00"),
            monthly_repayment=Decimal("1000.00"),
        ),
    )
    enquiries_6m: int = 1


class CreditBureauAdapter(Adapter[BureauRequest, BureauResponse]):
    name: ClassVar[str] = "credit_bureau"
    request_model = BureauRequest
    response_model = BureauResponse
    scenarios = frozenset(
        {"standard", "delinquent", "inconsistent_data", "service_unavailable",
         "timeout", "invalid_response"}
    )  # fmt: skip
    default_scenario = "standard"
    audit_fields = ("credit_score", "missed_payments_12m")

    def __init__(
        self, *args: Any, profiles: dict[str, BureauProfile] | None = None, **kw: Any
    ) -> None:
        super().__init__(*args, **kw)
        self.profiles = profiles or {}

    def _simulate(self, request: BureauRequest, scenario: str) -> dict[str, Any]:
        if scenario == "service_unavailable":
            raise IntegrationUnavailableError("bureau unavailable (simulated)")
        if scenario == "timeout":
            self.sleep_past_timeout()
        if scenario == "invalid_response":
            return {"credit_score": "excellent"}
        p = self.profiles.get(request.applicant_ref, BureauProfile())
        obligations = [o.model_dump(mode="json") for o in p.obligations]
        bal = sum((o.outstanding_balance for o in p.obligations), Decimal("0"))
        rep = sum((o.monthly_repayment for o in p.obligations), Decimal("0"))
        out: dict[str, Any] = {
            "bureau_reference": ref("SYN-BUR", request.applicant_ref),
            "credit_score": p.credit_score,
            "obligations": obligations,
            "total_outstanding_balance": str(bal),
            "total_monthly_repayment": str(rep),
            "missed_payments_12m": 0,
            "max_days_past_due": 0,
            "enquiries_6m": p.enquiries_6m,
            "generated_at": self.clock().isoformat(),
        }
        if scenario == "delinquent":
            out.update(
                credit_score=min(p.credit_score, 540), missed_payments_12m=3, max_days_past_due=90
            )
        if scenario == "inconsistent_data":
            out.update(total_monthly_repayment=str(rep + Decimal("500.00")), max_days_past_due=45)
        return out
