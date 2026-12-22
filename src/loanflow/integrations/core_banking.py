"""SIMULATED core-banking adapter with an ILLUSTRATIVE contract.

It is not an integration with Temenos T24/Transact or any other core banking product, and its
operation names do not mirror any vendor API. It exposes read-only lookups and a schedule preview.

Loan BOOKING and DISBURSEMENT are deliberately NOT implemented: ``BookingGateway`` is a future
interface whose only implementation raises ``BookingNotAvailableError``. Phase 4 would have to add
a real implementation that first verifies a recorded human approval; nothing here can do so.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from loanflow.domain.models import LoanProduct
from loanflow.finance.calculations import ScheduleRow, repayment_schedule
from loanflow.integrations.base import SIMULATION_LABEL
from loanflow.integrations.errors import BookingNotAvailableError

LABEL = SIMULATION_LABEL + " (illustrative contract; not Temenos T24)"


class CustomerRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    customer_ref: str = Field(pattern=r"^SYN-CUST-\d{6}$")
    national_id_ref: str = Field(pattern=r"^SYN-\d{6}$")
    full_name_on_file: str
    status: Literal["active", "dormant", "closed"] = "active"
    simulated: Literal[True] = True


class ProductEligibility(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    product_id: str
    available: bool
    reason: str = ""
    simulated: Literal[True] = True


class LoanAccountValidation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    valid: bool
    reasons: list[str]
    simulated: Literal[True] = True


class SchedulePreview(BaseModel):
    """Non-binding preview; the repayment schedule remains owned by loanflow.finance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    binding: Literal[False] = False
    simulated: Literal[True] = True
    installments: list[ScheduleRow]


class BookingGateway(ABC):
    """FUTURE interface (Phase 4+). Intentionally unusable today."""

    @abstractmethod
    def book_loan(self, application_id: UUID, approval_id: UUID) -> str: ...

    @abstractmethod
    def disburse(self, loan_account_ref: str, approval_id: UUID) -> str: ...


class DisabledBookingGateway(BookingGateway):
    def book_loan(self, application_id: UUID, approval_id: UUID) -> str:
        raise BookingNotAvailableError("loan booking is not implemented before Phase 4")

    def disburse(self, loan_account_ref: str, approval_id: UUID) -> str:
        raise BookingNotAvailableError("disbursement is not implemented before Phase 4")


@dataclass
class SimulatedCoreBanking:
    """In-memory synthetic ledger of customers. No persistence, no network."""

    customers: dict[str, CustomerRecord]
    products: dict[str, LoanProduct]
    label: str = LABEL

    def lookup_customer(self, national_id_ref: str) -> CustomerRecord | None:
        return next(
            (c for c in self.customers.values() if c.national_id_ref == national_id_ref), None
        )

    def validate_customer(self, customer_ref: str, expected_name: str) -> tuple[bool, list[str]]:
        c = self.customers.get(customer_ref)
        if c is None:
            return False, ["CUSTOMER_NOT_FOUND"]
        reasons = []
        if c.status != "active":
            reasons.append(f"CUSTOMER_{c.status.upper()}")
        if " ".join(c.full_name_on_file.lower().split()) != " ".join(expected_name.lower().split()):
            reasons.append("NAME_MISMATCH")
        return not reasons, reasons

    def product_eligibility(
        self, product_id: str, amount: Decimal, tenor: int
    ) -> ProductEligibility:
        p = self.products.get(product_id)
        if p is None:
            return ProductEligibility(
                product_id=product_id, available=False, reason="UNKNOWN_PRODUCT"
            )
        if not (p.min_amount <= amount <= p.max_amount):
            return ProductEligibility(
                product_id=product_id, available=False, reason="AMOUNT_OUT_OF_RANGE"
            )
        if not (p.min_tenor_months <= tenor <= p.max_tenor_months):
            return ProductEligibility(
                product_id=product_id, available=False, reason="TENOR_OUT_OF_RANGE"
            )
        return ProductEligibility(product_id=product_id, available=True)

    def validate_loan_account(self, account_ref: str) -> LoanAccountValidation:
        """Structural check only; no accounts can exist because booking is not implemented."""
        ok = account_ref.startswith("SYN-LOAN-") and account_ref[9:].isdigit()
        return LoanAccountValidation(
            valid=False, reasons=["NO_ACCOUNT_BOOKED"] if ok else ["BAD_REF"]
        )

    def preview_schedule(self, product_id: str, amount: Decimal, tenor: int) -> SchedulePreview:
        p = self.products[product_id]
        rows = repayment_schedule(amount, p.annual_rate_pct, tenor, p.rate_method)
        return SchedulePreview(installments=rows)
