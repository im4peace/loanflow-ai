"""Typed agent inputs/outputs. Outputs are frozen Pydantic models persisted with each execution."""

import re
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from loanflow.documents.crosscheck import CrossDocFinding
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


_FORBIDDEN_IN_SUMMARY = re.compile(r"[<>{}\[\]`\\|]|https?:|www\.|@|\x00|\bUNTRUSTED\b", re.I)


class Narrative(AgentModel):
    """Schema the LLM must satisfy for free-text summaries. Never carries decisions.

    Strict: one field, plain prose only (no markup, links, code, JSON or delimiter text),
    bounded length and sentences. Passing the schema proves the SHAPE only; the grounding
    guard then checks the content against the trusted facts."""

    summary: str = Field(min_length=1, max_length=600)

    @field_validator("summary")
    @classmethod
    def _plain_prose(cls, v: str) -> str:
        if _FORBIDDEN_IN_SUMMARY.search(v):
            raise ValueError("summary must be plain prose")
        if len(re.findall(r"[.!?](?:\s|$)", v)) > 6:
            raise ValueError("summary too long")
        return v.strip()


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
    bureau_issues: list[str] = Field(default_factory=list)  # data-quality codes from the adapter
    provenance: list[str] = Field(default_factory=list)  # integration call evidence refs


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
    # "not_applicable": legacy/preloaded evidence. "unverified"/"mismatch" block computation.
    income_verification: Literal["verified", "unverified", "mismatch", "not_applicable"] = (
        "not_applicable"
    )
    provenance: list[str] = Field(default_factory=list)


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


# ---- document intelligence ----
class DocumentInput(AgentModel):
    document_id: str
    filename: str
    content_b64: str = Field(repr=False)  # raw bytes: never logged, never sent to any model


class DocumentIntelligenceInput(AgentModel):
    documents: list[DocumentInput]
    required_types: list[str]
    applicant_name: str | None = None
    declared_income: Decimal | None = None
    income_tolerance: Decimal = Decimal("0.10")
    applicant_dob: date | None = None
    applicant_employer: str | None = None
    as_of: date | None = None
    max_document_age_days: int | None = None


class DocumentSummary(AgentModel):
    document_id: str
    doc_type: str
    fields_found: list[str]
    missing_fields: list[str]
    invalid_fields: list[str]
    injection_flags: list[str]
    evidence_refs: list[str]
    rejected_reason: str | None = None


class DocumentIntelligenceResult(AgentModel):
    complete: bool
    documents: list[DocumentSummary]
    missing_document_types: list[str]
    consistency_issues: list[str]
    injection_detected: bool
    documented_income: Decimal | None = None
    issue_codes: list[str]
    findings: list[CrossDocFinding] = Field(
        default_factory=list
    )  # codes + evidence refs, never values
    ambiguous: list[str] = Field(
        default_factory=list
    )  # "<doc_type>.<field>": conflicting evidence, no value chosen


# ---- KYC / compliance ----
class KYCInput(AgentModel):
    # None means the call did not return a usable answer (see *_error)
    identity_status: str | None
    identity_error: str | None = None
    screening_status: str | None
    screening_error: str | None = None
    provenance: list[str] = Field(default_factory=list)


class KYCComplianceResult(AgentModel):
    kyc_status: Literal["verified", "failed", "needs_information", "unresolved"]
    compliance_status: Literal["clear", "needs_human_review", "blocked", "unresolved"]
    route: Literal["continue", "manual", "block", "retry"]
    reasons: list[str]
    verified: bool  # True only when identity is verified AND screening is clear
    requires_human_review: bool
