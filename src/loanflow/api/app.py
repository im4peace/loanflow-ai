"""FastAPI application factory."""

import logging
import re
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response

from loanflow.api import errors
from loanflow.api.routers import applications, auth, evaluation, monitoring
from loanflow.api.state import ApiConfig, AppState
from loanflow.auth.service import AuthService
from loanflow.config import Settings
from loanflow.evaluation.governance import GovernanceService
from loanflow.evaluation.governance_config import load_governance
from loanflow.integrations.suite import build_suite
from loanflow.orchestration.graph import WorkflowEngine
from loanflow.orchestration.services import build_services
from loanflow.persistence.container import Repositories
from loanflow.persistence.db import Database
from loanflow.persistence.eval_store import EvalStore
from loanflow.persistence.reporting import ReportingQueries
from loanflow.policy.config import load_policy, load_products
from loanflow.scenarios import ROOT, SimulatedCrash

log = logging.getLogger("loanflow.api")
_CID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
API_PREFIX = "/api/v1"


def build_state(config: ApiConfig, root: Path = ROOT) -> AppState:
    settings = Settings.from_env()
    policy = load_policy(root / "config" / "policy.default.toml")
    products = load_products(root / "config" / "products.default.toml")
    suite = build_suite(
        timeout_s=config.integration_timeout_s, max_retries=config.integration_retries
    )
    repos = Repositories.sqlite(Database(config.db_path))
    svc = build_services(policy, products, settings=settings, repos=repos, integrations=suite)
    auth_svc = AuthService(
        repos, svc.identity, svc.audit, svc.clock, session_ttl_s=config.session_ttl_s,
        max_failures=config.max_login_failures, window_s=config.login_window_s,
    )  # fmt: skip
    state = AppState(config, svc, auth_svc, None, ReportingQueries(repos.db), root=root)  # type: ignore[arg-type]

    def before_step(step: str) -> None:
        if state.crash_plan.get(state.current_app) == step:
            del state.crash_plan[state.current_app]  # interrupt exactly once
            raise SimulatedCrash(step)

    state.engine = WorkflowEngine(svc, before_step=before_step)
    state.governance = GovernanceService(EvalStore(repos.db), svc.identity, svc.audit, svc.clock)
    state.gov_config = load_governance(root / "config" / "ai_governance.toml")
    return state


def create_app(config: ApiConfig | None = None, state: AppState | None = None) -> FastAPI:
    config = config or ApiConfig()
    app = FastAPI(
        title="LoanFlow AI API",
        version="1.0.0-phase4",
        description=(
            "SIMULATED banking demo. Synthetic data only; every integration is a simulation. "
            "Agents recommend; only an authenticated human reviewer records a decision."
        ),
        docs_url=f"{API_PREFIX}/docs", openapi_url=f"{API_PREFIX}/openapi.json", redoc_url=None,
    )  # fmt: skip
    app.state.loanflow = state or build_state(config)
    errors.install(app)
    if config.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=config.cors_origins,
                           allow_headers=["Authorization", "Content-Type", "Idempotency-Key",
                                          "X-Correlation-ID"],
                           allow_methods=["GET", "POST"])  # fmt: skip

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        inbound = request.headers.get("x-correlation-id", "")
        cid = inbound if _CID.match(inbound) else uuid.uuid4().hex
        token = errors.correlation_id_var.set(cid)
        try:
            response: Response = await call_next(request)
        except Exception:  # pragma: no cover - handlers normally convert everything
            log.exception("unhandled error cid=%s", cid)
            raise
        finally:
            errors.correlation_id_var.reset(token)
        response.headers["X-Correlation-ID"] = cid
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    for r in (auth.router, auth.users_router, applications.aux, applications.router,
              monitoring.health, monitoring.agents, monitoring.integrations, monitoring.audit,
              monitoring.dashboard, monitoring.demo, evaluation.router,
              evaluation.governance):  # fmt: skip
        app.include_router(r, prefix=API_PREFIX)
    return app
