"""AI evaluation and model-governance endpoints (read-mostly).

There is deliberately NO endpoint that runs an evaluation: mock runs use ``scripts/run_evaluation.py``
and any external/local-model run needs a typed human confirmation on a terminal, which an HTTP
request can never provide. Decisions take the reviewer from the SESSION; bodies never name one.
"""

import hashlib

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import Field

from loanflow.api.deps import current_ctx, get_state, require  # noqa: F401
from loanflow.api.errors import ApiError
from loanflow.api.schemas import Req
from loanflow.api.state import AppState
from loanflow.auth.service import AuthContext
from loanflow.evaluation.engine import export_json

router = APIRouter(prefix="/evaluations", tags=["evaluation"])
governance = APIRouter(prefix="/governance", tags=["governance"])


class ExceptionIn(Req):
    metric_key: str = Field(min_length=1, max_length=60)
    justification: str = Field(min_length=1, max_length=2000)


class DecisionIn(Req):
    accept: bool
    reason: str = Field(min_length=1, max_length=2000)


class ChangeIn(Req):
    kind: str = Field(min_length=1, max_length=20)
    subject_id: str = Field(min_length=1, max_length=120)
    from_version: str = Field(min_length=1, max_length=60)
    to_version: str = Field(min_length=1, max_length=60)
    run_id: str = Field(min_length=1, max_length=64)
    rationale: str = Field(min_length=1, max_length=2000)


class ChangeDecisionIn(Req):
    approve: bool
    reason: str = Field(min_length=1, max_length=2000)


def _run_or_404(state: AppState, run_id: str) -> dict:
    row = state.governance.store.get_run(run_id)
    if row is None:
        raise ApiError(404, "NOT_FOUND", "evaluation run not found")
    return row


@router.get("", summary="Recorded evaluation runs, newest first")
def list_runs(
    limit: int = Query(50, ge=1, le=200),
    _: AuthContext = Depends(require("eval:read")),
    state: AppState = Depends(get_state),
):
    return {
        "items": state.governance.store.list_runs(limit),
        "external_model_evaluated": any(
            r["provider_kind"] != "mock" for r in state.governance.store.list_runs(200)
        ),
    }


@router.get("/latest", summary="Latest full report, optionally per provider kind and split")
def latest(
    provider_kind: str | None = Query(None, pattern="^(mock|openai_compatible|ollama)$"),
    split: str | None = Query(None, pattern="^(dev|heldout)$"),
    _: AuthContext = Depends(require("eval:read")),
    state: AppState = Depends(get_state),
):
    for r in state.governance.store.list_runs(200):
        if (provider_kind is None or r["provider_kind"] == provider_kind) and (
            split is None or r["split"] == split
        ):
            return _run_or_404(state, r["run_id"])
    raise ApiError(404, "NOT_FOUND", "no matching evaluation run recorded")


@router.get("/exceptions", summary="Evaluation exceptions (human-reviewed)")
def list_exceptions(
    run_id: str | None = Query(None, max_length=64),
    _: AuthContext = Depends(require("eval:read")),
    state: AppState = Depends(get_state),
):
    return {"items": state.governance.store.list_exceptions(run_id)}


@router.get("/{run_id}", summary="One full evaluation report")
def get_run(
    run_id: str,
    _: AuthContext = Depends(require("eval:read")),
    state: AppState = Depends(get_state),
):
    return _run_or_404(state, run_id)


@router.get(
    "/{run_id}/acceptance",
    summary="Predefined acceptance criteria of the run's dataset, checked against this run",
)
def acceptance(
    run_id: str,
    _: AuthContext = Depends(require("eval:read")),
    state: AppState = Depends(get_state),
):
    from loanflow.evaluation.acceptance import check_report

    run = _run_or_404(state, run_id)
    res = check_report(run["report"])
    return {"available": res is not None, **(res or {})}


@router.get("/{run_id}/export", summary="Reproducible JSON export with its SHA-256")
def export_run(
    run_id: str,
    _: AuthContext = Depends(require("eval:read")),
    state: AppState = Depends(get_state),
):
    row = _run_or_404(state, run_id)
    from loanflow.evaluation.engine import RunReport

    body = export_json(RunReport.model_validate(row["report"]))
    return Response(
        body,
        media_type="application/json",
        headers={
            "X-Report-SHA256": hashlib.sha256(body.encode()).hexdigest(),
            "Content-Disposition": f'attachment; filename="eval-{run_id[:8]}.json"',
        },
    )


@router.post(
    "/{run_id}/exceptions",
    status_code=201,
    summary="Raise an exception for a FAILED gate (never hides the failure)",
)
def raise_exception(
    run_id: str,
    body: ExceptionIn,
    ctx: AuthContext = Depends(require("eval:raise")),
    state: AppState = Depends(get_state),
):
    eid = state.governance.raise_exception(
        ctx.principal, run_id, body.metric_key, body.justification
    )
    return {"exception_id": eid, "status": "pending", "run_overall_unchanged": True}


@router.post(
    "/exceptions/{exception_id}/decision",
    summary="Accept or reject an exception (risk reviewer; not the raiser)",
)
def decide_exception(
    exception_id: str,
    body: DecisionIn,
    ctx: AuthContext = Depends(require("eval:decide")),
    state: AppState = Depends(get_state),
):
    return {
        "status": state.governance.decide_exception(
            ctx.principal, exception_id, body.accept, body.reason
        )
    }


@governance.get(
    "/registry",
    summary="Gates, model registry, prompt registry (with drift check) and known limitations",
)
def registry(_: AuthContext = Depends(require("eval:read")), state: AppState = Depends(get_state)):
    return state.governance.registry_view(state.gov_config)


@governance.get(
    "/remediation",
    summary="Remediation register (root causes, fixes, open items) with checks derived from stored runs; committed run roles",
)
def remediation(
    _: AuthContext = Depends(require("eval:read")), state: AppState = Depends(get_state)
):
    from loanflow.evaluation import remediation as rem

    runs = [
        state.governance.store.get_run(r["run_id"]) for r in state.governance.store.list_runs(500)
    ]
    runs = [r for r in runs if r]
    reg = rem.load_register()
    return {
        "register_version": reg.register_version,
        "note": reg.note,
        "defects": rem.verify(reg, runs),
        "run_roles": rem.run_index(),
    }


@governance.post(
    "/model-changes",
    status_code=201,
    summary="Request a model/prompt/provider change (administrator)",
)
def request_change(
    body: ChangeIn,
    ctx: AuthContext = Depends(require("model:request")),
    state: AppState = Depends(get_state),
):
    rid = state.governance.request_change(
        ctx.principal,
        body.kind,
        body.subject_id,
        body.from_version,
        body.to_version,
        body.run_id,
        body.rationale,
    )
    return {"request_id": rid, "status": "requested"}


@governance.post(
    "/model-changes/{request_id}/decision",
    summary="Approve or reject (risk reviewer; needs held-out evidence)",
)
def decide_change(
    request_id: str,
    body: ChangeDecisionIn,
    ctx: AuthContext = Depends(require("model:decide")),
    state: AppState = Depends(get_state),
):
    return state.governance.decide_change(ctx.principal, request_id, body.approve, body.reason)
