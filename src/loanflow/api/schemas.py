"""Typed request/response models. Money is a Decimal serialised as a string."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from loanflow.domain.enums import DecisionOutcome, EmploymentStatus, LoanPurpose
from loanflow.domain.models import (
    AgentExecution,
    CreditReport,
    IncomeAssessment,
    UnderwritingRecommendation,
)
from loanflow.finance.calculations import ScheduleRow
from loanflow.policy.engine import PolicyEvaluation

T = TypeVar("T")
Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]


class Req(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Resp(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Paged(Resp, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


# ---------------- auth ----------------
class LoginIn(Req):
    username: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=200)


class UserOut(Resp):
    user_id: UUID
    username: str
    display_name: str
    role: str
    role_label: str
    active: bool = True
    capabilities: list[str] = []


class LoginOut(Resp):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    user: UserOut


class UserCreateIn(Req):
    username: str = Field(min_length=3, max_length=40)
    display_name: str = Field(min_length=1, max_length=80)
    role: str
    password: str = Field(min_length=12, max_length=200)


# ---------------- applicants / applications ----------------
class ApplicantIn(Req):
    full_name: str = Field(min_length=2, max_length=120, pattern=r"^[A-Za-z][A-Za-z .'\-]+$")
    date_of_birth: date
    nationality: str = Field(min_length=2, max_length=60)
    employment_status: EmploymentStatus = EmploymentStatus.SALARIED
    employer_name: str | None = Field(default=None, max_length=120)
    gross_monthly_income: Money


class ApplicantOut(Resp):
    applicant_id: UUID
    national_id_ref: str
    full_name: str
    date_of_birth: date
    nationality: str
    employment_status: str
    employer_name: str | None
    gross_monthly_income: Decimal
    is_synthetic: bool = True


class ApplicationCreateIn(Req):
    applicant_id: UUID | None = None
    applicant: ApplicantIn | None = None
    product_id: str = Field(min_length=1, max_length=30)
    requested_amount: Money
    tenor_months: int = Field(ge=1, le=600)
    purpose: LoanPurpose = LoanPurpose.PERSONAL
    existing_obligations: Money = Decimal("0.00")
    synthetic_documents: bool = False  # generate a matching synthetic document pair
    scenario: str | None = Field(
        default=None, description="demo scenario key (see /demo/scenarios)"
    )


class ApplicationSummary(Resp):
    application_id: UUID
    applicant_id: UUID
    applicant_name: str
    applicant_ref: str
    product_id: str
    requested_amount: Decimal
    tenor_months: int
    purpose: str
    status: str
    submitted_at: datetime
    owner: str | None = None


class ApplicationCreated(Resp):
    application: ApplicationSummary
    duplicate: bool
    note: str = ""


class TimelineEntry(Resp):
    sequence: int
    timestamp: datetime
    event_type: str
    actor_type: str
    actor_id: str
    summary: str
    details: dict[str, Any]


class DocumentOut(Resp):
    document_id: UUID
    safe_name: str
    sha256: str
    size_bytes: int
    uploaded_at: datetime


class CalcIn(Req):
    product_id: str
    requested_amount: Money
    tenor_months: int = Field(ge=1, le=600)
    annual_rate_pct: Decimal | None = Field(default=None, ge=0, le=100)


class CalcOut(Resp):
    product_id: str
    rate_method: str
    annual_rate_pct: Decimal
    monthly_repayment: Decimal
    total_repayment: Decimal
    total_interest: Decimal
    within_product_limits: bool
    problems: list[str]
    schedule: list[ScheduleRow]
    label: str = "ILLUSTRATIVE - demonstration only; not an offer"


# ---------------- workflow / assessment ----------------
class IntegrationCallOut(Resp):
    call_id: UUID
    application_id: UUID
    adapter: str
    status: str
    response_code: int
    correlation_id: str
    duration_ms: int
    retry_count: int
    failure_reason: str | None
    scenario: str
    created_at: datetime
    from_cache: bool = False


class WorkflowStatus(Resp):
    application_id: UUID
    status: str
    stage: str
    checkpoint_status: str | None
    completed_steps: list[str]
    routes: dict[str, str]
    note: str
    last_error: str
    correlation_id: str | None
    governance_ok: bool | None
    can_resume: bool
    executions: list[AgentExecution]
    integration_calls: list[IntegrationCallOut]
    llm_mode: str
    parallel_group: list[str]
    pipeline: list[dict]


class AssessmentOut(Resp):
    application: ApplicationSummary
    applicant: ApplicantOut
    credit_report: CreditReport | None
    income_assessment: IncomeAssessment | None
    credit_assessment: dict | None
    affordability: dict | None
    policy: PolicyEvaluation | None
    kyc: dict | None
    verification: dict | None
    documents: dict | None
    schedule: list[ScheduleRow]
    monthly_repayment: Decimal | None
    bureau_disclaimer: str
    narratives: list[dict]


class RecommendationOut(Resp):
    recommendation: UnderwritingRecommendation
    is_current: bool
    current_fingerprint: str


class DecisionIn(Req):
    recommendation_id: UUID
    recommendation_version: int = Field(ge=1)
    application_fingerprint: str = Field(min_length=64, max_length=64)
    outcome: DecisionOutcome
    reason: str = Field(min_length=5, max_length=1000)


class DecisionOut(Resp):
    decision_id: UUID
    application_id: UUID
    recommendation_id: UUID
    recommendation_version: int
    outcome: str
    decided_by: str
    reason: str
    decided_at: datetime
    resulting_status: str
    summary: str


class ScenarioConfigIn(Req):
    scenario: str = Field(min_length=1, max_length=40)
    reset_breaker: bool = True
