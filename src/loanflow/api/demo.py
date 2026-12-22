"""Application creation (manual form or demo scenario) and the demo-mode scenario controls.

Everything is SYNTHETIC. Scenario selection only sets the simulated adapters' behaviour for ONE
synthetic applicant reference; it never touches policy, authority or workflow rules."""

from decimal import Decimal
from uuid import UUID, uuid4

from loanflow.api import views
from loanflow.api.errors import ApiError
from loanflow.api.routers.applications import build_bureau_profile, make_applicant
from loanflow.api.schemas import ApplicationCreated, ApplicationCreateIn, ApplicationSummary
from loanflow.api.state import AppState
from loanflow.auth.service import AuthContext
from loanflow.demo_catalog import BY_KEY, EVIL_LINES, SCENARIOS, DemoScenario
from loanflow.domain.enums import EmploymentStatus
from loanflow.domain.models import Applicant
from loanflow.integrations.base import SimulationConfig
from loanflow.persistence.errors import NotFoundError
from loanflow.scenarios import synthetic_documents
from loanflow.workflow.case_service import CaseFile

ADAPTER_KEYS = ("identity", "screening", "bureau", "income")


def adapter_obj(state: AppState, key: str):
    suite = state.svc.integrations
    if suite is None or key not in ADAPTER_KEYS:
        raise ApiError(404, "NOT_FOUND", f"unknown integration {key!r}")
    return getattr(suite, key)


def set_override(state: AppState, adapter_key: str, applicant_ref: str, scenario: str) -> None:
    ad = adapter_obj(state, adapter_key)
    if scenario not in ad.scenarios:
        raise ApiError(
            422, "INVALID_SIMULATION_CONFIG", f"{adapter_key}: unknown scenario {scenario!r}"
        )
    ov = dict(ad.config.overrides)
    ov[applicant_ref] = scenario
    ad.config = SimulationConfig(default=ad.config.default, overrides=ov)


def _demo_applicant(state: AppState, sc: DemoScenario) -> Applicant:
    base = {
        "full_name": "Demo Applicant "
        + "".join(chr(65 + int(c, 16) % 26) for c in uuid4().hex[:5]),
        "date_of_birth": "1990-06-01",
        "nationality": "Emirati",
        "employment_status": EmploymentStatus.SALARIED,
        "employer_name": "Demo Holdings LLC",
        "gross_monthly_income": Decimal("20000.00"),
    }
    from loanflow.api.schemas import ApplicantIn

    return make_applicant(state, ApplicantIn.model_validate(base))


def create_from_request(
    state: AppState, ctx: AuthContext, body: ApplicationCreateIn
) -> ApplicationCreated:
    svc = state.svc
    sc = BY_KEY.get(body.scenario) if body.scenario else None
    if body.scenario and sc is None:
        raise ApiError(422, "UNKNOWN_SCENARIO", f"unknown scenario {body.scenario!r}")
    if sc and not state.config.demo_mode:
        raise ApiError(403, "DEMO_MODE_DISABLED", "demo scenarios are disabled on this server")
    if (body.applicant_id is None) == (body.applicant is None) and not sc:
        raise ApiError(422, "VALIDATION_ERROR", "provide exactly one of applicant_id or applicant")
    product = svc.products.get(body.product_id)
    if product is None:
        raise ApiError(422, "UNKNOWN_PRODUCT", f"unknown product {body.product_id!r}")
    if sc:
        applicant = _demo_applicant(state, sc)
    elif body.applicant_id:
        try:
            applicant = svc.repos.applicants.get(body.applicant_id)
        except NotFoundError:
            raise ApiError(404, "NOT_FOUND", "applicant not found") from None
    else:
        from loanflow.api.routers.applications import make_applicant as mk

        applicant = mk(state, body.applicant)  # type: ignore[arg-type]
    amount = sc.amount if sc else body.requested_amount
    tenor = 24 if sc else body.tenor_months
    prod_id = "PL-STD" if sc else body.product_id
    app = views.new_application(applicant, prod_id, amount, tenor, body.purpose, svc.clock())
    if sc:  # configure the simulated services for this ONE synthetic applicant
        for key, scenario in sc.adapters.items():
            set_override(state, key, applicant.national_id_ref, scenario)
    obligations = body.existing_obligations
    if svc.integrations is not None and obligations > 0:
        svc.integrations.bureau.profiles[applicant.national_id_ref] = build_bureau_profile(
            obligations
        )
    res = svc.submissions.submit(CaseFile(applicant, app))
    dup_seen = res.duplicate
    if sc and sc.duplicate_submission:
        again = svc.submissions.submit(
            CaseFile(applicant, app.model_copy(update={"application_id": uuid4()}))
        )
        dup_seen = again.duplicate  # the second submission resolved to the original
    if not res.duplicate:
        state.reporting.set_owner(res.application_id, str(ctx.user.user_id))
    if (body.synthetic_documents or sc) and not res.duplicate:
        docs = synthetic_documents(
            applicant,
            salary_doc=not (sc and sc.omit_salary_certificate),
            extra_lines=EVIL_LINES if sc and sc.injection else None,
        )
        for name, raw in docs:
            svc.documents.add(res.application_id, name, raw)
    if sc and sc.crash_before:
        state.crash_plan[str(res.application_id)] = sc.crash_before
    row = views.load_row(state, res.application_id)
    summary: ApplicationSummary = views.summary(row)
    return ApplicationCreated(
        application=summary, duplicate=dup_seen,
        note="Duplicate of an existing request; the original application was returned."
        if dup_seen else "Submitted. Run the workflow to start the agents.",
    )  # fmt: skip


def catalogue() -> list[dict]:
    return [
        {"key": s.key, "number": s.number, "title": s.title, "description": s.description,
         "expected_status": s.expected_status, "expected_reason": s.expected_reason,
         "resume_hint": s.resume_hint, "adapters": s.adapters}
        for s in SCENARIOS
    ]  # fmt: skip


_ = UUID
