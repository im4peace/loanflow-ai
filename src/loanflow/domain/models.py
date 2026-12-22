"""Typed domain models. Monetary values are Decimal in AED; datetimes are tz-aware."""

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from loanflow.domain.enums import (
    ActorType,
    AgentName,
    ApplicationStatus,
    AuditEventType,
    DecisionOutcome,
    EmploymentStatus,
    ExecutionStatus,
    LoanPurpose,
    RateMethod,
    RecommendationOutcome,
)

Money = Annotated[Decimal, Field(max_digits=14, decimal_places=2)]
NonNegMoney = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]


class DomainModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)


def _require_aware(v: datetime) -> datetime:
    if v.tzinfo is None or v.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return v


class Applicant(DomainModel):
    applicant_id: UUID
    full_name: str = Field(min_length=1, max_length=120)
    date_of_birth: date
    nationality: str = Field(min_length=2, max_length=60)
    national_id_ref: str = Field(pattern=r"^SYN-\d{6}$")  # synthetic reference only
    employment_status: EmploymentStatus
    employer_name: str | None = Field(default=None, max_length=120)
    gross_monthly_income: NonNegMoney
    is_synthetic: Literal[True] = True


class LoanProduct(DomainModel):
    product_id: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=120)
    currency: Literal["AED"] = "AED"
    rate_method: RateMethod
    annual_rate_pct: Annotated[Decimal, Field(ge=0, le=100)]
    min_amount: PositiveMoney
    max_amount: PositiveMoney
    min_tenor_months: int = Field(ge=1, le=600)
    max_tenor_months: int = Field(ge=1, le=600)

    @model_validator(mode="after")
    def _ranges(self) -> "LoanProduct":
        if self.min_amount > self.max_amount:
            raise ValueError("min_amount must not exceed max_amount")
        if self.min_tenor_months > self.max_tenor_months:
            raise ValueError("min_tenor_months must not exceed max_tenor_months")
        return self


class LoanApplication(DomainModel):
    application_id: UUID
    applicant_id: UUID
    product_id: str
    requested_amount: PositiveMoney
    tenor_months: int = Field(ge=1, le=600)
    purpose: LoanPurpose
    status: ApplicationStatus = ApplicationStatus.SUBMITTED
    submitted_at: datetime

    _aware = field_validator("submitted_at")(_require_aware)


class CreditReport(DomainModel):
    applicant_id: UUID
    bureau_source: Literal["SIMULATED_BUREAU"] = "SIMULATED_BUREAU"
    credit_score: int = Field(ge=300, le=900)
    existing_monthly_obligations: NonNegMoney
    active_facilities: int = Field(ge=0)
    missed_payments_12m: int = Field(ge=0)
    generated_at: datetime

    _aware = field_validator("generated_at")(_require_aware)


class IncomeAssessment(DomainModel):
    applicant_id: UUID
    verified_monthly_income: NonNegMoney
    method: Literal["declared", "payslip_verified", "bank_statement_verified"]
    income_stable: bool
    notes: str = ""


class AgentExecution(DomainModel):
    execution_id: UUID
    application_id: UUID
    agent: AgentName
    status: ExecutionStatus
    started_at: datetime
    finished_at: datetime | None = None
    llm_provider: str = "none"  # "none" for purely deterministic steps
    input_summary: str = ""
    output_summary: str = ""
    error: str | None = None

    _aware_start = field_validator("started_at")(_require_aware)

    @model_validator(mode="after")
    def _consistent(self) -> "AgentExecution":
        if self.finished_at is not None:
            _require_aware(self.finished_at)
            if self.finished_at < self.started_at:
                raise ValueError("finished_at precedes started_at")
        if self.status == ExecutionStatus.RUNNING and self.finished_at is not None:
            raise ValueError("a running execution cannot have finished_at")
        if self.status == ExecutionStatus.FAILED and not self.error:
            raise ValueError("a failed execution must record an error")
        return self


class UnderwritingRecommendation(DomainModel):
    """Advisory output only. It never changes application status by itself."""

    recommendation_id: UUID
    application_id: UUID
    outcome: RecommendationOutcome
    debt_burden_ratio: Decimal = Field(ge=0)
    rationale: list[str] = Field(min_length=1)
    policy_version: str
    issued_by: AgentName = AgentName.UNDERWRITING
    requires_human_decision: Literal[True] = True
    created_at: datetime

    _aware = field_validator("created_at")(_require_aware)


class ApprovalDecision(DomainModel):
    """Binding decision. Only a named human may make one."""

    decision_id: UUID
    application_id: UUID
    recommendation_id: UUID
    outcome: DecisionOutcome
    decided_by: str = Field(min_length=1, max_length=120)
    decided_by_type: Literal[ActorType.HUMAN] = ActorType.HUMAN
    reason: str = Field(min_length=1, max_length=1000)
    decided_at: datetime

    _aware = field_validator("decided_at")(_require_aware)

    @field_validator("decided_by")
    @classmethod
    def _not_an_agent(cls, v: str) -> str:
        if v.strip().lower() in {a.value for a in AgentName} | {"system", "agent", "ai"}:
            raise ValueError("decided_by must identify a human, not an agent or system")
        return v


GENESIS_HASH = "0" * 64


class AuditEvent(DomainModel):
    """Append-only, hash-chained audit record (tamper-evident, not tamper-proof)."""

    event_id: UUID
    application_id: UUID | None
    timestamp: datetime
    event_type: AuditEventType
    actor_type: ActorType
    actor_id: str = Field(min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str = Field(pattern=r"^[0-9a-f]{64}$", default=GENESIS_HASH)
    event_hash: str = Field(pattern=r"^[0-9a-f]{64}$|^$", default="")

    _aware = field_validator("timestamp")(_require_aware)

    def compute_hash(self) -> str:
        payload = self.model_dump(mode="json", exclude={"event_hash"})
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(blob.encode()).hexdigest()

    def sealed(self) -> "AuditEvent":
        return self.model_copy(update={"event_hash": self.compute_hash()})

    def verify(self) -> bool:
        return self.event_hash == self.compute_hash()
