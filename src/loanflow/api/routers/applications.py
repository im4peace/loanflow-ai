import hashlib
import json
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Header, Query, Response, UploadFile
from fastapi.responses import JSONResponse

from loanflow.api import views
from loanflow.api.deps import can, current_ctx, get_state, require
from loanflow.api.errors import ApiError
from loanflow.api.schemas import (
    ApplicantIn,
    ApplicantOut,
    ApplicationCreated,
    ApplicationCreateIn,
    ApplicationSummary,
    AssessmentOut,
    CalcIn,
    CalcOut,
    DecisionIn,
    DecisionOut,
    DocumentOut,
    Paged,
    RecommendationOut,
    TimelineEntry,
    WorkflowStatus,
)
from loanflow.api.state import AppState
from loanflow.auth.service import AuthContext
from loanflow.domain.enums import ApplicationStatus as S
from loanflow.domain.enums import AuditEventType, DecisionOutcome
from loanflow.domain.models import Applicant
from loanflow.integrations.base import SimulationConfig
from loanflow.integrations.bureau import BureauObligation, BureauProfile
from loanflow.persistence.errors import NotFoundError
from loanflow.persistence.reporting import Page
from loanflow.workflow.approval import current_fingerprint
from loanflow.workflow.case_service import CaseFile

router = APIRouter(prefix="/applications", tags=["applications"])
aux = APIRouter(tags=["reference"])
RUNNABLE = {
    S.DRAFT,
    S.SUBMITTED,
    S.FAILED,
    S.VALIDATING,
    S.ASSESSMENT_IN_PROGRESS,
    S.PENDING_UNDERWRITING,
}


def authorize_view(state: AppState, ctx: AuthContext, application_id: UUID) -> views.ApplicationRow:
    """Application-level access control. Loan operations users see only applications they own;
    a foreign id answers 404 (no existence oracle) and is audited."""
    row = views.load_row(state, application_id)
    if not can(ctx, "view:all") and row.owner != str(ctx.user.user_id):
        state.svc.audit.record(
            AuditEventType.ACCESS_DENIED, ctx.principal, application_id,
            {"action": "view", "reason": "not owner"},
        )  # fmt: skip
        raise ApiError(404, "NOT_FOUND", "application not found")
    return row


def _scope(ctx: AuthContext) -> str | None:
    return None if can(ctx, "view:all") else str(ctx.user.user_id)


# ------------------------------------------------------------------ reference data
@aux.get("/products", tags=["reference"], summary="Loan products (illustrative)")
def products(_: AuthContext = Depends(current_ctx), state: AppState = Depends(get_state)):
    return [
        {**p.model_dump(mode="json"), "label": "ILLUSTRATIVE product; not a real offer"}
        for p in state.svc.products.values()
    ]


@aux.post(
    "/calculator", response_model=CalcOut, summary="Monthly repayment (deterministic Decimal)"
)
def calculator(
    body: CalcIn, _: AuthContext = Depends(current_ctx), state: AppState = Depends(get_state)
) -> CalcOut:
    return views.calculate(state, body.product_id, body.requested_amount, body.tenor_months,
                           body.annual_rate_pct)  # fmt: skip


@aux.get("/applicants", response_model=list[ApplicantOut], summary="Synthetic applicants")
def applicants(
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
    q: str | None = Query(default=None, max_length=60),
):
    rows = state.svc.repos.db.conn.execute(
        "SELECT payload FROM applicants ORDER BY rowid"
    ).fetchall()
    out = [views.applicant_out(Applicant.model_validate_json(r["payload"])) for r in rows]
    if q:
        out = [a for a in out if q.lower() in a.full_name.lower() or q.upper() in a.national_id_ref]
    return out


def make_applicant(state: AppState, body: ApplicantIn) -> Applicant:
    conn = state.svc.repos.db.conn
    while True:
        ref = f"SYN-{uuid4().int % 900000 + 100000}"
        if not conn.execute(
            "SELECT 1 FROM applicants WHERE json_extract(payload,'$.national_id_ref') = ?", (ref,)
        ).fetchone():
            break
    a = Applicant(applicant_id=uuid4(), national_id_ref=ref, **body.model_dump(mode="python"))
    state.svc.repos.applicants.add(a)
    return a


# ------------------------------------------------------------------ create / list
def _idem_lookup(state: AppState, ctx: AuthContext, key: str, rh: str):
    row = state.svc.repos.db.conn.execute(
        "SELECT request_hash, status_code, response_json FROM api_idempotency "
        "WHERE user_id = ? AND idem_key = ?",
        (str(ctx.user.user_id), key),
    ).fetchone()
    if row is None:
        return None
    if row["request_hash"] != rh:
        raise ApiError(
            422, "IDEMPOTENCY_KEY_REUSED", "this Idempotency-Key was used with a different request"
        )
    return JSONResponse(json.loads(row["response_json"]), row["status_code"],
                        headers={"Idempotent-Replay": "true"})  # fmt: skip


@router.post(
    "",
    response_model=ApplicationCreated,
    status_code=201,
    summary="Create and submit an application",
)
def create_application(
    body: ApplicationCreateIn,
    ctx: AuthContext = Depends(require("app:create")),
    state: AppState = Depends(get_state),
    idempotency_key: str | None = Header(default=None, min_length=8, max_length=64),
):
    from loanflow.api.demo import create_from_request

    rh = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
    if idempotency_key:
        hit = _idem_lookup(state, ctx, idempotency_key, rh)
        if hit is not None:
            return hit
    created = create_from_request(state, ctx, body)
    payload = created.model_dump(mode="json")
    if idempotency_key:
        state.svc.repos.db.conn.execute(
            "INSERT OR IGNORE INTO api_idempotency VALUES (?, ?, ?, ?, ?)",
            (str(ctx.user.user_id), idempotency_key, rh, 201, json.dumps(payload)),
        )
    return created


@router.get("", response_model=Paged[ApplicationSummary], summary="Search applications")
def list_applications(
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
    status: list[str] | None = Query(default=None),
    product_id: str | None = Query(default=None, max_length=30),
    q: str | None = Query(default=None, max_length=60),
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    valid = {s.value for s in S}
    bad = [s for s in (status or []) if s not in valid]
    if bad:
        raise ApiError(422, "VALIDATION_ERROR", f"unknown status filter {bad}")
    rows, total = state.reporting.list_applications(
        Page(page, page_size), status=status, product_id=product_id, q=q,
        date_from=date_from.isoformat() if date_from else None,
        date_to=date_to.isoformat() if date_to else None, owner_user_id=_scope(ctx),
    )  # fmt: skip
    return Paged[ApplicationSummary](items=[views.summary(r) for r in rows], total=total,
                                     page=page, page_size=page_size)  # fmt: skip


@router.get("/{application_id}", response_model=ApplicationSummary)
def get_application(
    application_id: UUID,
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
):
    return views.summary(authorize_view(state, ctx, application_id))


@router.get("/{application_id}/timeline", response_model=list[TimelineEntry])
def get_timeline(
    application_id: UUID,
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
):
    authorize_view(state, ctx, application_id)
    return views.timeline(state, application_id)


# ------------------------------------------------------------------ documents
@router.get("/{application_id}/documents", response_model=list[DocumentOut])
def list_documents(
    application_id: UUID,
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
):
    authorize_view(state, ctx, application_id)
    return [
        DocumentOut(
            document_id=d.document_id,
            safe_name=d.safe_name,
            sha256=d.sha256,
            size_bytes=d.size_bytes,
            uploaded_at=d.uploaded_at,
        )  # fmt: skip
        for d, _ in state.svc.repos.documents.list_for_application(application_id)
    ]


@router.post("/{application_id}/documents", response_model=DocumentOut, status_code=201,
             summary="Upload a synthetic PDF document")  # fmt: skip
def upload_document(
    application_id: UUID,
    file: UploadFile = File(...),
    ctx: AuthContext = Depends(require("doc:upload")),
    state: AppState = Depends(get_state),
):
    authorize_view(state, ctx, application_id)
    limit = state.config.max_upload_bytes
    data = file.file.read(limit + 1)  # never read more than limit+1 bytes into memory
    if len(data) > limit:
        raise ApiError(413, "FILE_TOO_LARGE", f"file exceeds {limit} bytes")
    d = state.svc.documents.add(application_id, file.filename or "", data)
    return DocumentOut(document_id=d.document_id, safe_name=d.safe_name, sha256=d.sha256,
                       size_bytes=d.size_bytes, uploaded_at=d.uploaded_at)  # fmt: skip


@router.post("/{application_id}/documents/synthetic", response_model=list[DocumentOut], status_code=201,
             summary="Generate the standard SYNTHETIC document pair for this applicant")  # fmt: skip
def synthetic_documents(
    application_id: UUID,
    ctx: AuthContext = Depends(require("doc:upload")),
    state: AppState = Depends(get_state),
):
    from loanflow.scenarios import synthetic_documents as gen

    row = authorize_view(state, ctx, application_id)
    have = {d.safe_name for d, _ in state.svc.repos.documents.list_for_application(application_id)}
    out = []
    for name, raw in gen(row.applicant):
        if name in have:
            continue
        d = state.svc.documents.add(application_id, name, raw)
        out.append(DocumentOut(document_id=d.document_id, safe_name=d.safe_name, sha256=d.sha256,
                               size_bytes=d.size_bytes, uploaded_at=d.uploaded_at))  # fmt: skip
    return out


# ------------------------------------------------------------------ workflow
@router.get("/{application_id}/workflow", response_model=WorkflowStatus)
def workflow(
    application_id: UUID,
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
):
    authorize_view(state, ctx, application_id)
    return views.workflow_status(state, application_id)


@router.post("/{application_id}/workflow/run", response_model=WorkflowStatus,
             summary="Start or resume the workflow (idempotent)")  # fmt: skip
def run_workflow(
    application_id: UUID,
    response: Response,
    ctx: AuthContext = Depends(require("app:run")),
    state: AppState = Depends(get_state),
):
    from loanflow.scenarios import SimulatedCrash

    row = authorize_view(state, ctx, application_id)
    if row.application.status not in RUNNABLE:
        raise ApiError(
            409, "INVALID_WORKFLOW_STATE",
            f"cannot run the workflow while the application is {row.application.status.value}",
        )  # fmt: skip
    state.current_app = str(application_id)
    try:
        state.engine.run(application_id)
    except SimulatedCrash as crash:  # controlled demo interruption; the checkpoint survives
        state.svc.audit.record(
            AuditEventType.WORKFLOW_CHECKPOINT, ctx.principal, application_id,
            {"simulated_interruption_before": str(crash)},
        )  # fmt: skip
        response.headers["X-Simulated-Interruption"] = str(crash)
    finally:
        state.current_app = ""
    return views.workflow_status(state, application_id)


# ------------------------------------------------------------------ assessment / recommendation
@router.get("/{application_id}/assessment", response_model=AssessmentOut)
def get_assessment(
    application_id: UUID,
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
):
    authorize_view(state, ctx, application_id)
    return views.assessment(state, application_id)


@router.get("/{application_id}/recommendations", response_model=list[RecommendationOut])
def get_recommendations(
    application_id: UUID,
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
):
    authorize_view(state, ctx, application_id)
    rec = state.svc.repos.recommendations.latest(application_id)
    if rec is None:
        return []
    fp = current_fingerprint(state.svc.repos, application_id)
    return [RecommendationOut(recommendation=rec, is_current=rec.application_fingerprint == fp,
                              current_fingerprint=fp)]  # fmt: skip


# ------------------------------------------------------------------ decisions
def _decision_out(state: AppState, d) -> DecisionOut:
    status = state.svc.repos.applications.get(d.application_id)[0].status
    text = {
        "approved": "Approved by a named human reviewer (simulated; no booking or disbursement exists).",
        "declined": "Declined by a named human reviewer.",
        "returned_for_info": "Returned to the applicant for more information by a named human reviewer.",
    }[d.outcome.value]
    return DecisionOut(
        decision_id=d.decision_id, application_id=d.application_id,
        recommendation_id=d.recommendation_id, recommendation_version=d.recommendation_version,
        outcome=d.outcome.value, decided_by=d.decided_by, reason=d.reason, decided_at=d.decided_at,
        resulting_status=status.value, summary=text,
    )  # fmt: skip


@router.get("/{application_id}/decisions", response_model=list[DecisionOut])
def list_decisions(
    application_id: UUID,
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
):
    authorize_view(state, ctx, application_id)
    return [
        _decision_out(state, d) for d in state.svc.repos.approvals.for_application(application_id)
    ]


@router.post("/{application_id}/decisions", response_model=DecisionOut, status_code=201,
             summary="Record a binding human decision (server-verified identity)")  # fmt: skip
def decide(
    application_id: UUID,
    body: DecisionIn,
    ctx: AuthContext = Depends(require("decide:approve", "decide:decline", "decide:return")),
    state: AppState = Depends(get_state),
):
    authorize_view(state, ctx, application_id)
    cap = {DecisionOutcome.APPROVED: "decide:approve", DecisionOutcome.DECLINED: "decide:decline",
           DecisionOutcome.RETURNED_FOR_INFO: "decide:return"}[body.outcome]  # fmt: skip
    if not can(ctx, cap):
        state.svc.audit.record(
            AuditEventType.ACCESS_DENIED, ctx.principal, application_id,
            {"action": "decide", "outcome": body.outcome.value, "role": ctx.user.role},
        )  # fmt: skip
        raise ApiError(
            403, "FORBIDDEN", f"role {ctx.user.role!r} may not record '{body.outcome.value}'"
        )
    # The reviewer is the SESSION's principal. Nothing in the request body names a reviewer.
    d = state.svc.approval.decide(
        ctx.principal, application_id, body.recommendation_id, body.recommendation_version,
        body.application_fingerprint, body.outcome, body.reason,
    )  # fmt: skip
    return _decision_out(state, d)


# helpers re-exported for the demo module
def build_bureau_profile(existing_obligations: Decimal) -> BureauProfile | None:
    if existing_obligations <= 0:
        return None
    return BureauProfile(
        obligations=(
            BureauObligation(
                product_type="personal_loan",
                outstanding_balance=(existing_obligations * 24).quantize(Decimal("0.01")),
                monthly_repayment=existing_obligations,
            ),
        )
    )


__all__ = ["SimulationConfig", "CaseFile", "NotFoundError", "router", "aux"]
