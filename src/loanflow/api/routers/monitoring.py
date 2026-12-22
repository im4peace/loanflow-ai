"""Agents, integrations, audit, dashboard, health and demo-mode endpoints."""

import csv
import io
from collections import Counter
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse

from loanflow.api import views
from loanflow.api.demo import ADAPTER_KEYS, adapter_obj, catalogue, set_override
from loanflow.api.deps import can, current_ctx, get_state, locked, require
from loanflow.api.errors import ApiError
from loanflow.api.routers.applications import authorize_view
from loanflow.api.schemas import ScenarioConfigIn
from loanflow.api.state import AppState
from loanflow.auth.service import AuthContext
from loanflow.domain.enums import ApplicationStatus as S
from loanflow.domain.enums import AuditEventType
from loanflow.persistence.audit_verify import verify_chain
from loanflow.persistence.reporting import Page

agents = APIRouter(prefix="/agents", tags=["agents"])
integrations = APIRouter(prefix="/integrations", tags=["integrations"])
audit = APIRouter(prefix="/audit", tags=["audit"])
dashboard = APIRouter(prefix="/dashboard", tags=["dashboard"])
health = APIRouter(tags=["health"])
demo = APIRouter(prefix="/demo", tags=["demo"])

_ADAPTER_LABEL = {
    "identity": "Identity verification",
    "screening": "Sanctions / PEP screening",
    "bureau": "Credit bureau",
    "income": "Employer income verification",
}
_ADAPTER_NAME = {"identity": "identity_verification", "screening": "sanctions_screening",
                 "bureau": "credit_bureau", "income": "income_verification"}  # fmt: skip


def _owner(state: AppState, ctx: AuthContext) -> str | None:
    return None if can(ctx, "view:all") else str(ctx.user.user_id)


# ---------------------------------------------------------------- health
@health.get("/health", summary="Liveness and mode (unauthenticated, no sensitive data)")
def get_health(state: AppState = Depends(get_state), _: None = Depends(locked)):
    return {
        "status": "ok", "api_version": "v1", "simulated": True, "synthetic_data_only": True,
        "llm_provider": state.svc.settings.llm_provider,
        "llm_mode": "deterministic mock (no external model call)"
        if state.svc.settings.llm_provider == "mock" else state.svc.settings.llm_provider,
        "integration_mode": "simulation", "demo_mode": state.config.demo_mode,
    }  # fmt: skip


# ---------------------------------------------------------------- agents
@agents.get("/executions", summary="Agent executions (filter by application, agent, status)")
def executions(
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
    application_id: UUID | None = None,
    agent: str | None = Query(default=None, max_length=40),
    status: str | None = Query(default=None, max_length=20),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    if application_id:
        authorize_view(state, ctx, application_id)
    items, total = state.reporting.list_executions(
        Page(page, page_size), application_id=application_id, agent=agent, status=status,
        owner_user_id=_owner(state, ctx),
    )  # fmt: skip
    mock = state.svc.settings.llm_provider == "mock"
    rows = []
    for e in items:
        d = e.model_dump(mode="json")
        d["llm_mode"] = (
            "none (deterministic)"
            if e.llm_provider == "none"
            else ("mock (deterministic, not a real model)" if mock else e.llm_provider)
        )
        d["duration_ms"] = e.duration_ms
        rows.append(d)
    return {"items": rows, "total": total, "page": page, "page_size": page_size}


# ---------------------------------------------------------------- integrations
@integrations.get("/status", summary="SIMULATED integration status and circuit-breaker state")
def integration_status(
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
):
    stats = state.reporting.integration_stats()
    out = []
    for key in ADAPTER_KEYS:
        ad = adapter_obj(state, key)
        st = stats.get(ad.name, {})
        total = st.get("succeeded", 0) + st.get("failed", 0)
        out.append({
            "key": key, "name": ad.name, "label": _ADAPTER_LABEL[key], "simulated": True,
            "breaker_state": ad.breaker.state, "default_scenario": ad.config.default or ad.default_scenario,
            "override_count": len(ad.config.overrides), "available_scenarios": sorted(ad.scenarios),
            "timeout_s": ad.timeout_s, "max_retries": ad.max_retries, "calls": total,
            "succeeded": st.get("succeeded", 0), "failed": st.get("failed", 0),
            "last_status": st.get("last_status"), "last_call": st.get("last_call"),
            "availability_pct": round(100 * st.get("succeeded", 0) / total, 1) if total else None,
        })  # fmt: skip
    out.append({
        "key": "core_banking", "name": "core_banking_readonly", "label": "Core banking (read-only)",
        "simulated": True, "breaker_state": "n/a", "calls": None, "available_scenarios": [],
        "note": "Read-only simulated lookups. Booking and disbursement do not exist in this product.",
    })  # fmt: skip
    return {"integrations": out, "label": "ALL INTEGRATIONS ARE SIMULATED - no live banking, bureau, "
            "identity or screening system is contacted"}  # fmt: skip


@integrations.get("/calls", summary="Integration call history")
def integration_calls(
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
    adapter: str | None = Query(default=None, max_length=40),
    application_id: UUID | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
):
    if application_id:
        authorize_view(state, ctx, application_id)
    items, total = state.reporting.list_integration_calls(
        Page(page, page_size), adapter=adapter, application_id=application_id,
        owner_user_id=_owner(state, ctx),
    )  # fmt: skip
    return {"items": [views.call_out(c).model_dump(mode="json") for c in items], "total": total,
            "page": page, "page_size": page_size}  # fmt: skip


@integrations.post("/{adapter}/scenario", summary="Set a simulated adapter's behaviour (demo mode)")
def configure_scenario(
    adapter: str,
    body: ScenarioConfigIn,
    ctx: AuthContext = Depends(require("sim:configure")),
    state: AppState = Depends(get_state),
):
    if not state.config.demo_mode:
        raise ApiError(403, "DEMO_MODE_DISABLED", "simulation controls are disabled on this server")
    from loanflow.integrations.base import SimulationConfig

    ad = adapter_obj(state, adapter)
    if body.scenario not in ad.scenarios:
        raise ApiError(422, "INVALID_SIMULATION_CONFIG", f"unknown scenario {body.scenario!r}")
    # per-applicant demo overrides are cleared so the new behaviour applies to every case
    ad.config = SimulationConfig(default=body.scenario, overrides={})
    if body.reset_breaker:
        ad.breaker.record_success()
    state.svc.audit.record(
        AuditEventType.SCENARIO_CONFIGURED, ctx.principal, None,
        {"adapter": ad.name, "scenario": body.scenario, "breaker": ad.breaker.state},
    )  # fmt: skip
    return {
        "adapter": adapter,
        "default_scenario": body.scenario,
        "breaker_state": ad.breaker.state,
    }


# ---------------------------------------------------------------- audit
@audit.get("/events", summary="Audit timeline (search/filter, newest first)")
def audit_events(
    ctx: AuthContext = Depends(require("audit:read")),
    state: AppState = Depends(get_state),
    application_id: UUID | None = None,
    event_type: str | None = Query(default=None, max_length=40),
    actor_type: str | None = Query(default=None, max_length=20),
    q: str | None = Query(default=None, max_length=60),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
):
    items, total = state.reporting.list_audit(
        Page(page, page_size), application_id=application_id, event_type=event_type,
        actor_type=actor_type, q=q,
    )  # fmt: skip
    return {"items": [e.model_dump(mode="json") for e in items], "total": total, "page": page,
            "page_size": page_size}  # fmt: skip


@audit.get("/verify", summary="Verify the hash chain and any external checkpoints")
def audit_verify(
    ctx: AuthContext = Depends(require("audit:verify")), state: AppState = Depends(get_state)
):
    rep = verify_chain(state.svc.repos.db)
    out = {"chain_ok": rep.ok, "events_checked": rep.checked, "head_sequence": rep.head_sequence,
           "problems": rep.errors[:20],
           "checkpoint": {"configured": False}}  # fmt: skip
    cfg = state.config
    if cfg.checkpoint_dir and cfg.checkpoint_key:
        from loanflow.persistence.audit_checkpoint import (
            LocalFileCheckpointPublisher,
            verify_against_checkpoints,
        )

        cp = verify_against_checkpoints(
            state.svc.repos.db, LocalFileCheckpointPublisher(cfg.checkpoint_dir, cfg.checkpoint_key)
        )
        out["checkpoint"] = {
            "configured": True, "ok": cp.ok, "checkpoints": cp.checkpoints_checked,
            "latest_sequence": cp.latest_checkpoint_sequence,
            "truncation_detected": cp.truncation_detected, "problems": cp.errors[:20],
        }  # fmt: skip
    out["limits"] = ("Tamper-EVIDENT, not tamper-proof. Checkpoints are written to the same host as "
                     "the database, so they are a simulated anchor, not an independent one.")  # fmt: skip
    return out


@audit.post("/checkpoint", summary="Publish a signed local checkpoint of the audit head")
def audit_checkpoint(
    ctx: AuthContext = Depends(require("audit:checkpoint")), state: AppState = Depends(get_state)
):
    cfg = state.config
    if not (cfg.checkpoint_dir and cfg.checkpoint_key):
        raise ApiError(409, "CHECKPOINT_NOT_CONFIGURED", "no checkpoint directory/key configured")
    from loanflow.persistence.audit_checkpoint import (
        LocalFileCheckpointPublisher,
        publish_checkpoint,
    )

    cp = publish_checkpoint(
        state.svc.repos.db, LocalFileCheckpointPublisher(cfg.checkpoint_dir, cfg.checkpoint_key)
    )
    state.svc.audit.record(AuditEventType.CHECKPOINT_PUBLISHED, ctx.principal, None,
                           {"sequence": cp.sequence})  # fmt: skip
    return {"sequence": cp.sequence, "simulated_anchor": True}


@audit.get(
    "/export", response_class=PlainTextResponse, summary="Sanitised CSV export of audit events"
)
def audit_export(
    ctx: AuthContext = Depends(require("audit:export")),
    state: AppState = Depends(get_state),
    application_id: UUID | None = None,
):
    items, _ = state.reporting.list_audit(Page(1, 100), application_id=application_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["sequence", "timestamp", "event_type", "actor_type", "actor_id", "application_id",
                "event_hash"])  # fmt: skip
    for e in items:
        # details are intentionally omitted from the export: ids/statuses only live in the API view
        w.writerow([e.sequence, e.timestamp.isoformat(), e.event_type.value, e.actor_type.value,
                    e.actor_id, e.application_id or "", e.event_hash])  # fmt: skip
    return PlainTextResponse(buf.getvalue(), media_type="text/csv")


# ---------------------------------------------------------------- dashboard
@dashboard.get("/metrics", summary="Executive metrics computed from stored records")
def metrics(
    ctx: AuthContext = Depends(require("view:all", "view:own")),
    state: AppState = Depends(get_state),
):
    owner = _owner(state, ctx)
    counts = state.reporting.status_counts(owner)
    total = sum(counts.values())
    g = lambda *ss: sum(counts.get(s.value, 0) for s in ss)  # noqa: E731
    durations = [d for a, d in state.reporting.processing_durations_s()]
    avg = round(sum(durations) / len(durations), 3) if durations else None
    ex = state.reporting.execution_status_counts()
    ex_tot: Counter = Counter()
    for per in ex.values():
        ex_tot.update(per)
    stats = state.reporting.integration_stats()
    kpis = {
        "total": total,
        "in_progress": g(S.DRAFT, S.SUBMITTED, S.VALIDATING, S.ASSESSMENT_IN_PROGRESS, S.PENDING_UNDERWRITING),
        "pending_human_review": g(S.PENDING_HUMAN_REVIEW),
        "approved": g(S.APPROVED), "declined": g(S.REJECTED),
        "policy_ineligible": g(S.POLICY_INELIGIBLE),
        "returned_for_information": g(S.RETURNED_FOR_INFORMATION), "failed": g(S.FAILED),
    }  # fmt: skip
    ach = ["submitted", "validating", "assessment_in_progress", "pending_underwriting",
           "pending_human_review"]  # fmt: skip
    funnel = [{"stage": "Submitted", "count": total}]
    reached = total - counts.get("draft", 0)
    funnel[0]["count"] = reached
    funnel.append({"stage": "Reached human review", "count": counts.get("pending_human_review", 0)
                   + counts.get("approved", 0) + counts.get("rejected", 0)})  # fmt: skip
    funnel.append(
        {
            "stage": "Decided by a human",
            "count": counts.get("approved", 0) + counts.get("rejected", 0),
        }
    )
    integ = []
    for key in ADAPTER_KEYS:
        ad = adapter_obj(state, key)
        st = stats.get(ad.name, {})
        n = st.get("succeeded", 0) + st.get("failed", 0)
        integ.append({"key": key, "label": _ADAPTER_LABEL[key], "breaker": ad.breaker.state, "calls": n,
                      "availability_pct": round(100 * st.get("succeeded", 0) / n, 1) if n else None})  # fmt: skip
    recent, _ = state.reporting.list_audit(Page(1, 40)) if can(ctx, "audit:read") else ([], 0)
    recent = [
        e for e in recent if not e.event_type.value.startswith(("login", "logout", "session"))
    ][:8]  # business activity only; authentication events live on the audit page
    _ = ach
    return {
        "kpis": kpis, "status_distribution": counts, "funnel": funnel,
        "processing": {"measured_applications": len(durations), "avg_seconds": avg,
                       "max_seconds": round(max(durations), 3) if durations else None,
                       "per_application": [{"application_id": a, "seconds": round(d, 3)}
                                           for a, d in state.reporting.processing_durations_s()[-30:]],
                       "basis": "first to last audit event per application (measured)"},
        "agent_executions": {"total": sum(ex_tot.values()), "succeeded": ex_tot.get("succeeded", 0),
                             "failed": ex_tot.get("failed", 0), "by_agent": ex},
        "integrations": integ,
        "recent_activity": [{"sequence": e.sequence, "timestamp": e.timestamp.isoformat(),
                             "event_type": e.event_type.value, "actor_id": e.actor_id,
                             "application_id": str(e.application_id) if e.application_id else None}
                            for e in recent],
        "note": "Computed from demo records in this database. Not production performance.",
    }  # fmt: skip


# ---------------------------------------------------------------- demo
@demo.get("/scenarios", summary="The ten reproducible synthetic scenarios")
def scenarios(_: AuthContext = Depends(current_ctx), state: AppState = Depends(get_state)):
    return {"enabled": state.config.demo_mode, "scenarios": catalogue()}


__all__ = ["set_override"]
