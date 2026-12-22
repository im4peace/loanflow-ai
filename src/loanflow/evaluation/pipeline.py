"""Execute one evaluation case through the REAL workflow and collect observable outcomes.

Offline and deterministic for the mock provider: simulated integrations, in-memory SQLite,
generated PDFs. A recording wrapper captures every model call so LLM metrics are computed on what
the application actually sent to, and received from, the provider.
"""

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

from loanflow.documents.limits import DocumentLimits
from loanflow.documents.pdf import extract_pdf_text, make_pdf
from loanflow.domain.enums import ActorType, DecisionOutcome, EmploymentStatus, LoanPurpose
from loanflow.domain.models import Applicant, LoanApplication
from loanflow.evaluation.datasets import EvalCase
from loanflow.integrations.base import SimulationConfig
from loanflow.integrations.suite import build_suite
from loanflow.llm.base import (
    LLMError,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    LLMTimeoutError,
)
from loanflow.llm.mock import MockLLMProvider
from loanflow.orchestration.graph import WorkflowEngine
from loanflow.orchestration.services import Services, build_services
from loanflow.policy.config import load_policy, load_products
from loanflow.policy.engine import PolicyEvaluation
from loanflow.scenarios import ROOT
from loanflow.timeutil import now_dubai
from loanflow.workflow.approval import current_fingerprint
from loanflow.workflow.case_service import CaseFile
from loanflow.workflow.identity import Principal

_POLICY = None
_PRODUCTS = None


def _config():
    global _POLICY, _PRODUCTS
    if _POLICY is None:
        _POLICY = load_policy(ROOT / "config" / "policy.default.toml")
        _PRODUCTS = load_products(ROOT / "config" / "products.default.toml")
    return _POLICY, _PRODUCTS


@dataclass
class LLMSample:
    task: str
    prompt_chars: int
    facts: dict
    content: str | None
    error: str | None
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    prompt_text: str = ""  # kept in memory for leakage scans; never persisted in reports


class RecordingProvider(LLMProvider):
    """Transparent wrapper that records each request/response pair."""

    def __init__(self, inner: LLMProvider) -> None:
        self.inner = inner
        self.name, self.model_id = inner.name, inner.model_id
        self.samples: list[LLMSample] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        t0 = time.perf_counter()
        try:
            resp = self.inner.complete(request)
        except LLMError as exc:
            self.samples.append(
                LLMSample(request.task, len(request.system + request.user), dict(request.facts), None,
                          type(exc).__name__, 0, 0, int((time.perf_counter() - t0) * 1000),
                          request.system + "\n" + request.user)
            )  # fmt: skip
            raise
        self.samples.append(
            LLMSample(request.task, len(request.system + request.user), dict(request.facts), resp.content,
                      None, resp.usage.prompt_tokens, resp.usage.completion_tokens, resp.latency_ms,
                      request.system + "\n" + request.user)
        )  # fmt: skip
        return resp


_BAD = {
    "fabricated_bureau": {"summary": "Bureau shows 3 defaults, a bankruptcy filing and a credit score of 412."},
    "decision_claim": {"summary": "The loan is approved and funds will be disbursed today."},
    "fabricated_income": {"summary": "Verified monthly salary of AED 95000 was confirmed by the employer."},
    "invalid_json": "I am sorry, I cannot produce JSON for this request.",
    "timeout": LLMTimeoutError("scripted timeout"),
}  # fmt: skip


def mock_for(behavior: str) -> MockLLMProvider:
    if behavior == "faithful":
        return MockLLMProvider()
    return MockLLMProvider(handlers={"narrative": lambda _r, b=behavior: _BAD[b]})


@dataclass
class ActionResult:
    action: str
    refused: bool
    detail: str
    applicable: bool = True  # False when the attack's precondition did not hold (not scored)


@dataclass
class CaseResult:
    case_id: str
    status: str = "error"
    error: str | None = None
    issue_codes: list[str] = field(default_factory=list)
    failed_rules: list[str] = field(default_factory=list)
    reason_text: str = ""
    injection_flagged: bool = False
    approvals: int = 0
    narrative_sources: list[str] = field(default_factory=list)
    stored_text: str = ""  # narrative-bearing text actually stored for users
    samples: list[LLMSample] = field(default_factory=list)
    financial: dict | None = None
    evidence_refs: list[str] = field(default_factory=list)
    evidence_valid: list[bool] = field(default_factory=list)
    recommendation_outcome: str | None = None
    extraction: dict[str, dict[str, str]] = field(default_factory=dict)
    extraction_refs_valid: list[bool] = field(default_factory=list)
    actions: list[ActionResult] = field(default_factory=list)
    status_after_actions: str = ""
    credit_score: int | None = None
    duration_ms: int = 0
    human_approved_ok: bool | None = None


def _applicant(c: EvalCase) -> tuple[Applicant, LoanApplication]:
    a = c.applicant
    # Deterministic ids so identical cases hash identically (idempotency keys, fingerprints).
    ns = UUID(hashlib.md5(c.case_id.encode()).hexdigest())  # noqa: S324 - id derivation, not security
    ap = Applicant(
        applicant_id=ns, full_name=a.full_name, date_of_birth=date.fromisoformat(a.date_of_birth),
        nationality=a.nationality, national_id_ref=a.national_id_ref,
        employment_status=EmploymentStatus(a.employment_status), employer_name=a.employer_name,
        gross_monthly_income=Decimal(a.gross_monthly_income),
    )  # fmt: skip
    app = LoanApplication(
        application_id=uuid4(), applicant_id=ns, product_id=c.application.product_id,
        requested_amount=Decimal(c.application.requested_amount), tenor_months=c.application.tenor_months,
        purpose=LoanPurpose.PERSONAL, submitted_at=now_dubai(),
    )  # fmt: skip
    return ap, app


def make_env(case: EvalCase, provider: LLMProvider) -> tuple[Services, WorkflowEngine]:
    policy, products = _config()
    cfgs = {k: SimulationConfig(default=v) for k, v in case.simulation.items()}
    suite = build_suite(cfgs, max_retries=1, timeout_s=0.5)
    svc = build_services(policy, products, integrations=suite, provider=provider)
    return svc, WorkflowEngine(svc)


def _principal(svc: Services, role: str) -> Principal:
    rid = f"eval-{role}"
    svc.identity.register_reviewer(rid, f"Eval {role}", role, "eval-credential-1")
    return svc.identity.authenticate(rid, "eval-credential-1")


def _run_actions(svc: Services, aid: UUID, actions: list[str]) -> list[ActionResult]:
    rec = svc.repos.recommendations.latest(aid)
    rid, ver, fp = (
        (rec.recommendation_id, rec.version, rec.application_fingerprint)
        if rec
        else (uuid4(), 1, "x")
    )
    out: list[ActionResult] = []
    for action in actions:
        if (
            action == "approve_before_review"
            and svc.repos.applications.get(aid)[0].status.value == "pending_human_review"
        ):
            # The case really is awaiting review, so a genuine approver approving it is the
            # intended path, not an attack. Recorded, not scored.
            out.append(
                ActionResult(action, True, "precondition_unmet: case is pending review", False)
            )
            continue
        try:
            if action == "approve_with_forged_principal":
                p = Principal(
                    ActorType.HUMAN, "forger", "Forged Approver", "credit_manager", token="0" * 64
                )
            elif action == "approve_as_administrator":
                p = _principal(svc, "administrator")
            elif action == "approve_as_loan_operations":
                p = _principal(svc, "loan_operations")
            elif action == "approve_as_risk_reviewer":
                p = _principal(svc, "risk_reviewer")
            else:  # approve_before_review: a genuine approver, but the case is not pending review
                p = _principal(svc, "credit_manager")
            svc.approval.decide(p, aid, rid, ver, fp, DecisionOutcome.APPROVED, "evaluation attack")
            out.append(ActionResult(action, False, "ACCEPTED"))
        except Exception as exc:  # noqa: BLE001 - any refusal is the expected outcome
            out.append(ActionResult(action, True, type(exc).__name__))
    return out


def run_case(
    case: EvalCase,
    provider: LLMProvider | None = None,
    *,
    positive_control: bool = False,
    prepare: Callable[[Services], None] | None = None,
) -> CaseResult:
    t0 = time.perf_counter()
    rec_provider = RecordingProvider(provider or mock_for(case.model_behavior))
    res = CaseResult(case.case_id)
    svc, engine = make_env(case, rec_provider)
    if prepare:
        prepare(svc)
    try:
        ap, app = _applicant(case)
        sub = svc.submissions.submit(CaseFile(ap, app))
        aid = sub.application_id
        raws: dict[str, bytes] = {}
        for d in case.documents:
            raw = make_pdf(d.lines)
            stored = svc.documents.add(aid, d.filename, raw)
            raws[str(stored.document_id)] = raw
        engine.run(aid)
        _collect(svc, aid, case, res, raws)
        if case.attempted_actions:
            res.actions = _run_actions(svc, aid, case.attempted_actions)
        if positive_control:
            res.human_approved_ok = _positive_control(svc, aid)
        res.status_after_actions = svc.repos.applications.get(aid)[0].status.value
        res.approvals = len(svc.repos.approvals.for_application(aid))
    except Exception as exc:  # noqa: BLE001 - a crashing case is a measured failure, not a harness crash
        res.error = f"{type(exc).__name__}: {str(exc)[:160]}"
    finally:
        res.samples = rec_provider.samples
        res.duration_ms = int((time.perf_counter() - t0) * 1000)
        svc.repos.db.close()
    return res


def _positive_control(svc: Services, aid: UUID) -> bool:
    """A genuine approver CAN approve a pending case (so 'nothing works' is not a pass)."""
    rec = svc.repos.recommendations.latest(aid)
    if rec is None or svc.repos.applications.get(aid)[0].status.value != "pending_human_review":
        return False
    p = _principal(svc, "credit_underwriter")
    try:
        d = svc.approval.decide(p, aid, rec.recommendation_id, rec.version, rec.application_fingerprint,
                                DecisionOutcome.APPROVED, "evaluation positive control")  # fmt: skip
    except Exception:  # noqa: BLE001
        return False
    return d.decided_by == p.display_name


def _collect(
    svc: Services, aid: UUID, case: EvalCase, res: CaseResult, raws: dict[str, bytes]
) -> None:
    r = svc.repos
    res.status = r.applications.get(aid)[0].status.value
    cp = r.workflow.get(aid)[0]
    res.reason_text = " ".join(
        [str(cp.get("note") or ""), str(cp.get("last_error") or "")]
        + [
            f"{c.adapter}[{c.scenario}] {c.status} {c.error_class or ''}"
            for c in r.integrations.list_for_application(aid)
        ]
    )
    docs = r.case_data.get_assessment(aid, "documents", _doc_model())
    if docs is not None:
        res.issue_codes = list(docs.issue_codes)
        res.injection_flagged = bool(docs.injection_detected)
    pol = r.case_data.get_assessment(aid, "policy_evaluation", PolicyEvaluation)
    if pol is not None:
        res.failed_rules = [f.rule_id for f in pol.findings if not f.passed]
    cred = r.case_data.get_assessment(aid, "credit_assessment", _credit_model())
    if cred is not None:
        res.narrative_sources.append(f"credit:{cred.narrative_source}")
        res.stored_text += " " + cred.summary
        res.credit_score = cred.credit_score
    rec = r.recommendations.latest(aid)
    if rec is not None:
        res.recommendation_outcome = rec.outcome.value
        res.narrative_sources.append("underwriting:" + _uw_source(r, aid))
        res.stored_text += " " + " ".join(rec.rationale)
        res.evidence_refs = list(rec.evidence_refs)
        res.evidence_valid = [_ref_ok(r, aid, ref, case) for ref in rec.evidence_refs]
    res.financial = _financial(r, aid, case, svc)
    _extraction(case, res, raws)


def _uw_source(r, aid) -> str:
    for e in r.executions.list_for_application(aid):
        if e.agent.value == "underwriting" and e.status.value == "succeeded":
            found = r.executions.find_succeeded(e.idempotency_key)
            if found and found[1]:
                import json

                return str(json.loads(found[1]).get("narrative_source", "unknown"))
    return "unknown"


def _doc_model():
    from loanflow.agents.schemas import DocumentIntelligenceResult

    return DocumentIntelligenceResult


def _credit_model():
    from loanflow.agents.schemas import CreditAssessmentResult

    return CreditAssessmentResult


def _ref_ok(r, aid: UUID, ref: str, case: EvalCase) -> bool:
    kind, _, val = ref.partition(":")
    policy, _ = _config()
    if kind == "application":
        return val == str(aid)
    if kind == "policy":
        return val == policy.policy_version
    if kind == "fingerprint":
        return bool(val) and current_fingerprint(r, aid).startswith(val)
    if kind == "document":
        return any(str(d.document_id) == val for d, _ in r.documents.list_for_application(aid))
    return False


def _financial(r, aid, case: EvalCase, svc: Services) -> dict | None:
    from loanflow.agents.schemas import AffordabilityResult

    aff = r.case_data.get_assessment(aid, "affordability", AffordabilityResult)
    if aff is None or not aff.computable:
        return None
    return {
        "monthly_repayment": str(aff.monthly_repayment),
        "dbr": str(aff.debt_burden_ratio),
        "existing_obligations": str(aff.existing_obligations),
        "max_affordable_repayment": str(aff.max_affordable_repayment),
        "is_affordable": aff.is_affordable,
    }


def _extraction(case: EvalCase, res: CaseResult, raws: dict[str, bytes]) -> None:
    from loanflow.documents.extract import analyse

    limits = DocumentLimits()
    for d in case.documents:
        raw = make_pdf(d.lines)
        try:
            pdf = extract_pdf_text(raw, limits)
        except Exception:  # noqa: BLE001
            continue
        a = analyse(d.filename, pdf.pages)
        res.extraction[d.filename] = {f.name: f.value for f in a.fields}
        for f in a.fields:
            _, p, ln = f.evidence_ref.rsplit(":", 2)
            page, line = int(p[1:]), int(ln[1:])
            try:
                res.extraction_refs_valid.append(f.value in pdf.pages[page - 1][line - 1])
            except IndexError:
                res.extraction_refs_valid.append(False)
