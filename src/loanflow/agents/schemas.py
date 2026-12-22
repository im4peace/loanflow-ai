"""Typed agent inputs/outputs. Outputs are frozen Pydantic models persisted with each execution."""

from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from loanflow.domain.enums import ApplicationStatus, RecommendationOutcome
from loanflow.domain.models import (
    Applicant,
    CreditReport,
    IncomeAssessment,
    LoanApplication,
    LoanProduct,
)
from loanflow.policy.engine import PolicyEvaluation


class AgentModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Narrative(AgentModel):
    """Schema the LLM must satisfy for free-text summaries. Never carries decisions."""

    summary: str = Field(min_length=1, max_length=600)


# ---- onboarding ----
class OnboardingInput(AgentModel):
    applicant: Applicant
    application: LoanApplication
    known_product_ids: list[str]
    has_credit_report: bool
    has_income_assessment: bool
    as_of_year: int


class ValidationFinding(AgentModel):
    field: str
    code: str
    severity: Literal["error", "warning"]
    message: str


class OnboardingResult(AgentModel):
    complete: bool
    missing_fields: list[str]
    findings: list[ValidationFinding]


# ---- credit ----
class CreditInput(AgentModel):
    applicant_id: UUID
    credit_report: CreditReport | None


class RiskIndicator(AgentModel):
    code: str
    severity: Literal["low", "medium", "high"]
    detail: str


class CreditAssessmentResult(AgentModel):
    data_available: bool
    credit_score: int | None
    risk_band: Literal["low", "medium", "high", "unknown"]
    risk_indicators: list[RiskIndicator]
    missing: list[str]
    summary: str
    narrative_source: Literal["llm", "deterministic", "deterministic_fallback"]


# ---- affordability ----
class AffordabilityInput(AgentModel):
    application: LoanApplication
    product: LoanProduct
    income: IncomeAssessment | None
    credit_report: CreditReport | None
    max_dbr: Decimal


class AffordabilityResult(AgentModel):
    computable: bool
    reason: str = ""
    monthly_repayment: Decimal | None = None
    total_repayment: Decimal | None = None
    total_interest: Decimal | None = None
    existing_obligations: Decimal | None = None
    debt_burden_ratio: Decimal | None = None
    max_dbr: Decimal | None = None
    max_affordable_repayment: Decimal | None = None
    is_affordable: bool = False


# ---- underwriting ----
class UnderwritingInput(AgentModel):
    application_id: UUID
    policy: PolicyEvaluation
    credit: CreditAssessmentResult
    affordability: AffordabilityResult
    fingerprint: str


class UnderwritingOutput(AgentModel):
    outcome: RecommendationOutcome
    rationale: list[str] = Field(min_length=1)
    evidence_refs: list[str]
    debt_burden_ratio: Decimal
    narrative_source: Literal["llm", "deterministic_fallback"]
    requires_human_decision: Literal[True] = True


# ---- governance ----
class ExecutionDigest(AgentModel):
    agent: str
    status: str
    retry_count: int


class GovernanceInput(AgentModel):
    application_id: UUID
    status: ApplicationStatus
    completed_steps: list[str]
    executions: list[ExecutionDigest]
    has_policy_evaluation: bool
    policy_eligible: bool | None
    has_recommendation: bool
    recommendation_current: bool | None
    decision_count: int
    audit_chain_ok: bool


class GovernanceFinding(AgentModel):
    severity: Literal["info", "warning", "critical"]
    code: str
    detail: str


class GovernanceReport(AgentModel):
    ok: bool
    findings: list[GovernanceFinding]
