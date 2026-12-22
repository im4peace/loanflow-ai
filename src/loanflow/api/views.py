"""Server-side view builders: turn domain records into API payloads. No HTTP concerns here."""

from decimal import Decimal
from uuid import UUID

from loanflow.agents.schemas import (
    AffordabilityResult,
    CreditAssessmentResult,
    DocumentIntelligenceResult,
    KYCComplianceResult,
)
from loanflow.api.errors import ApiError
from loanflow.api.schemas import (
    ApplicantOut,
    ApplicationSummary,
    AssessmentOut,
    CalcOut,
    IntegrationCallOut,
    TimelineEntry,
    WorkflowStatus,
)
from loanflow.api.state import AppState
from loanflow.domain.enums import ApplicationStatus as S
from loanflow.domain.enums import AuditEventType
from loanflow.domain.models import Applicant, LoanApplication
from loanflow.domain.records import IntegrationCallRecord
from loanflow.finance.calculations import monthly_repayment, repayment_schedule, total_repayment
from loanflow.integrations.bureau import DISCLAIMER
from loanflow.orchestration.verification import VerificationSummary
from loanflow.persistence.errors import NotFoundError
from loanflow.persistence.reporting import ApplicationRow
from loanflow.policy.engine import PolicyEvaluation

IN_PROGRESS = {S.DRAFT, S.SUBMITTED, S.VALIDATING, S.ASSESSMENT_IN_PROGRESS, S.PENDING_UNDERWRITING}
DECIDED = {S.APPROVED, S.REJECTED}
RESUMABLE = {S.FAILED, S.SUBMITTED, S.VALIDATING, S.ASSESSMENT_IN_PROGRESS, S.PENDING_UNDERWRITING}
_CODES = {
    "IntegrationTimeoutError": 504,
    "IntegrationUnavailableError": 503,
    "IntegrationInvalidResponseError": 502,
    "CircuitOpenError": 503,
}
PIPELINE = [
    ("onboarding", "Onboarding", "customer_onboarding"),
    ("documents", "Document Intelligence", "document_intelligence"),
    ("verification", "Verification (parallel)", None),
    ("kyc", "KYC & Compliance", "kyc_compliance"),
    ("credit", "Credit Assessment", "credit_assessment"),
    ("affordability", "Affordability", "income_affordability"),
    ("policy", "Policy Evaluation", None),
    ("underwriting", "Underwriting Recommendation", "underwriting"),
    ("human_review", "Human Review", None),
]
ADAPTERS = ("identity_verification", "sanctions_screening", "credit_bureau", "income_verification")


def summary(row: ApplicationRow) -> ApplicationSummary:
    a, p = row.application, row.applicant
    return ApplicationSummary(
        application_id=a.application_id, applicant_id=a.applicant_id, applicant_name=p.full_name,
        applicant_ref=p.national_id_ref, product_id=a.product_id,
        requested_amount=a.requested_amount, tenor_months=a.tenor_months, purpose=a.purpose.value,
        status=a.status.value, submitted_at=a.submitted_at, owner=row.owner,
    )  # fmt: skip


def load_row(state: AppState, application_id: UUID) -> ApplicationRow:
    try:
        app, _ = state.svc.repos.applications.get(application_id)
        applicant = state.svc.repos.applicants.get(app.applicant_id)
    except NotFoundError:
        raise ApiError(404, "NOT_FOUND", "application not found") from None
    return ApplicationRow(app, applicant, state.reporting.owner_of(application_id))


def applicant_out(a: Applicant) -> ApplicantOut:
    return ApplicantOut.model_validate(a, from_attributes=True).model_copy(
        update={"employment_status": a.employment_status.value}
    )


def call_out(r: IntegrationCallRecord, from_cache: bool = False) -> IntegrationCallOut:
    code = 200 if r.status == "succeeded" else _CODES.get(r.error_class or "", 500)
    return IntegrationCallOut(
        call_id=r.call_id, application_id=r.application_id, adapter=r.adapter, status=r.status,
        response_code=code, correlation_id=r.correlation_id, duration_ms=r.latency_ms,
        retry_count=max(0, r.attempts - 1), failure_reason=r.error_class, scenario=r.scenario,
        created_at=r.created_at, from_cache=from_cache,
    )  # fmt: skip


def calculate(
    state: AppState, product_id: str, amount: Decimal, tenor: int, rate: Decimal | None
) -> CalcOut:
    p = state.svc.products.get(product_id)
    if p is None:
        raise ApiError(422, "UNKNOWN_PRODUCT", f"unknown product {product_id!r}")
    problems = []
    if not (p.min_amount <= amount <= p.max_amount):
        problems.append(f"amount must be between {p.min_amount} and {p.max_amount} AED")
    if not (p.min_tenor_months <= tenor <= p.max_tenor_months):
        problems.append(
            f"tenor must be between {p.min_tenor_months} and {p.max_tenor_months} months"
        )
    r = p.annual_rate_pct if rate is None else rate
    if amount <= 0:
        raise ApiError(422, "INVALID_AMOUNT", "amount must be positive")
    pay = monthly_repayment(amount, r, tenor, p.rate_method)  # deterministic Decimal finance engine
    tot = total_repayment(amount, r, tenor, p.rate_method)
    return CalcOut(
        product_id=product_id, rate_method=p.rate_method.value, annual_rate_pct=r,
        monthly_repayment=pay, total_repayment=tot, total_interest=tot - amount,
        within_product_limits=not problems, problems=problems,
        schedule=repayment_schedule(amount, r, tenor, p.rate_method),
    )  # fmt: skip


def timeline(state: AppState, application_id: UUID) -> list[TimelineEntry]:
    out = []
    for e in state.svc.repos.audit.list(application_id):
        d = e.details
        if e.event_type is AuditEventType.STATE_TRANSITION:
            text = f"{d.get('from')} -> {d.get('to')}" + (
                f" ({d['reason']})" if d.get("reason") else ""
            )
        elif e.event_type is AuditEventType.AGENT_EXECUTED:
            text = f"agent {e.actor_id} {d.get('status')} (retries {d.get('retry_count', 0)})"
        elif e.event_type is AuditEventType.INTEGRATION_CALLED:
            text = f"{d.get('adapter')} [{d.get('scenario')}] {d.get('status')}"
        elif e.event_type is AuditEventType.HUMAN_DECISION_RECORDED:
            text = f"human decision: {d.get('outcome')}"
        else:
            text = e.event_type.value.replace("_", " ")
        out.append(
            TimelineEntry(
                sequence=e.sequence,
                timestamp=e.timestamp,
                event_type=e.event_type.value,
                actor_type=e.actor_type.value,
                actor_id=e.actor_id,
                summary=text,
                details=d,
            )  # fmt: skip
        )
    return out


def workflow_status(state: AppState, application_id: UUID) -> WorkflowStatus:
    r = state.svc.repos
    app, _ = r.applications.get(application_id)
    got = state.svc.checkpoints.load(application_id)
    cp = got[0] if got else None
    execs = r.executions.list_for_application(application_id)
    calls = r.integrations.list_for_application(application_id)
    latest = {}
    for e in execs:  # list is chronological: last wins
        latest[e.agent.value] = e
    ok_calls = {c.adapter for c in calls if c.status == "succeeded"}
    bad_calls = {c.adapter for c in calls if c.status != "succeeded"} - ok_calls
    pipeline = []
    for key, label, agent in PIPELINE:
        if key == "verification":
            st = (
                "done" if ok_calls >= set(ADAPTERS)
                else "failed" if bad_calls else "pending"
            )  # fmt: skip
        elif key == "policy":
            st = (
                "done"
                if r.case_data.get_assessment(application_id, "policy_evaluation", PolicyEvaluation)
                else "pending"
            )
        elif key == "human_review":
            decided = app.status in DECIDED or bool(r.approvals.for_application(application_id))
            st = (
                "done"
                if decided
                else ("active" if app.status is S.PENDING_HUMAN_REVIEW else "pending")
            )
        else:
            e = latest.get(agent)
            st = (
                "pending"
                if e is None
                else {"succeeded": "done", "running": "running"}.get(e.status.value, "failed")
            )
        pipeline.append({"key": key, "label": label, "agent": agent, "state": st,
                         "parallel": key == "verification"})  # fmt: skip
    for p in pipeline:
        if p["state"] == "pending" and app.status in {
            S.FAILED,
            S.POLICY_INELIGIBLE,
            S.RETURNED_FOR_INFORMATION,
            S.REJECTED,
        }:
            p["state"] = "not_reached"  # a stop route was taken before this stage
    stage = next(
        (p["label"] for p in pipeline if p["state"] in {"failed", "running", "pending", "active"}),
        "Complete",
    )
    return WorkflowStatus(
        application_id=application_id,
        status=app.status.value,
        stage=stage,
        checkpoint_status=cp.status if cp else None,
        completed_steps=cp.completed if cp else [],
        routes=cp.routes if cp else {},
        note=cp.note if cp else "",
        last_error=cp.last_error if cp else "",
        correlation_id=cp.correlation_id if cp else None,
        governance_ok=cp.governance_ok if cp else None,
        can_resume=app.status in RESUMABLE,
        executions=execs,
        integration_calls=[call_out(c) for c in calls],
        llm_mode=state.svc.settings.llm_provider,
        parallel_group=list(ADAPTERS),
        pipeline=pipeline,
    )


def assessment(state: AppState, application_id: UUID) -> AssessmentOut:
    r = state.svc.repos
    row = load_row(state, application_id)
    app, applicant = row.application, row.applicant
    cd = r.case_data
    credit = cd.get_assessment(application_id, "credit_assessment", CreditAssessmentResult)
    aff = cd.get_assessment(application_id, "affordability", AffordabilityResult)
    kyc = cd.get_assessment(application_id, "kyc", KYCComplianceResult)
    ver = cd.get_assessment(application_id, "verification", VerificationSummary)
    docs = cd.get_assessment(application_id, "documents", DocumentIntelligenceResult)
    prod = state.svc.products.get(app.product_id)
    schedule, pay = [], None
    if prod:
        pay = monthly_repayment(
            app.requested_amount, prod.annual_rate_pct, app.tenor_months, prod.rate_method
        )
        schedule = repayment_schedule(
            app.requested_amount, prod.annual_rate_pct, app.tenor_months, prod.rate_method
        )
    narratives = []
    if credit:
        narratives.append({
            "title": "Credit assessment narrative", "text": credit.summary,
            "source": credit.narrative_source,
            "verified": False,
            "note": "Free text for the reader; never influences the outcome; not fact-checked.",
        })  # fmt: skip
    return AssessmentOut(
        application=summary(row), applicant=applicant_out(applicant),
        credit_report=cd.get_credit_report(app.applicant_id),
        income_assessment=cd.get_income_assessment(app.applicant_id),
        credit_assessment=credit.model_dump(mode="json") if credit else None,
        affordability=aff.model_dump(mode="json") if aff else None,
        policy=cd.get_assessment(application_id, "policy_evaluation", PolicyEvaluation),
        kyc=kyc.model_dump(mode="json") if kyc else None,
        verification=ver.model_dump(mode="json") if ver else None,
        documents=docs.model_dump(mode="json") if docs else None,
        schedule=schedule, monthly_repayment=pay, bureau_disclaimer=DISCLAIMER,
        narratives=narratives,
    )  # fmt: skip


def new_application(
    applicant: Applicant, product_id: str, amount, tenor, purpose, now
) -> LoanApplication:
    from uuid import uuid4

    return LoanApplication(
        application_id=uuid4(), applicant_id=applicant.applicant_id, product_id=product_id,
        requested_amount=amount, tenor_months=tenor, purpose=purpose, status=S.DRAFT,
        submitted_at=now,
    )  # fmt: skip
