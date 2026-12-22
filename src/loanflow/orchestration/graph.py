"""Typed LangGraph workflow.

submission -> onboarding -> [documents -> verification -> kyc ->] credit -> affordability
-> policy -> underwriting -> human queue. The bracketed stages exist only when simulated
integrations are configured (``Services.integrations``); without them the Phase 2 path is unchanged.
Every path ends at ``governance``. Nothing in this graph can approve a loan: the furthest it moves
a case is PENDING_HUMAN_REVIEW. Each step persists a checkpoint, so a crashed run resumes at the
first incomplete step; completed steps are skipped and their recorded routes replayed.
"""

import base64
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypedDict
from uuid import UUID, uuid4

from langgraph.graph import END, START, StateGraph

from loanflow.agents.schemas import (
    AffordabilityInput,
    AffordabilityResult,
    CreditAssessmentResult,
    CreditInput,
    DocumentInput,
    DocumentIntelligenceInput,
    DocumentIntelligenceResult,
    ExecutionDigest,
    GovernanceInput,
    KYCComplianceResult,
    KYCInput,
    OnboardingInput,
    OnboardingResult,
    UnderwritingInput,
    UnderwritingOutput,
)
from loanflow.domain.enums import ApplicationStatus, AuditEventType, ExecutionStatus
from loanflow.domain.models import UnderwritingRecommendation
from loanflow.llm.safety import safe_error
from loanflow.orchestration.services import Services
from loanflow.orchestration.verification import (
    VerificationSummary,
    credit_report_from,
    entry_from,
    income_from,
    requests_for,
)
from loanflow.persistence.audit_verify import verify_chain
from loanflow.policy.engine import PolicyEvaluation, evaluate_policy
from loanflow.workflow.approval import current_fingerprint
from loanflow.workflow.checkpoint import WorkflowCheckpoint
from loanflow.workflow.identity import SYSTEM, agent_principal

S = ApplicationStatus
PIPELINE = [
    S.SUBMITTED,
    S.VALIDATING,
    S.ASSESSMENT_IN_PROGRESS,
    S.PENDING_UNDERWRITING,
    S.PENDING_HUMAN_REVIEW,
]
RUNNABLE = {S.SUBMITTED, S.VALIDATING, S.ASSESSMENT_IN_PROGRESS, S.PENDING_UNDERWRITING}
SKIPPABLE = ("onboarding", "documents", "credit", "affordability", "policy", "underwriting")
# "verification" and "kyc" are deliberately NOT skippable: a failed integration is retried on
# resume, and both are idempotent (gateway cache + runner idempotency) so re-running is cheap.


class WorkflowState(TypedDict):
    application_id: str
    correlation_id: str
    route: str


class StepFailedError(Exception):
    """An agent run did not succeed; routes the case to the safe failure path."""


@dataclass(frozen=True)
class WorkflowOutcome:
    application_id: UUID
    status: ApplicationStatus
    checkpoint: WorkflowCheckpoint | None
    executed: bool  # False when the case was not in a runnable state


class WorkflowEngine:
    def __init__(self, svc: Services, before_step: Callable[[str], None] | None = None) -> None:
        self.svc = svc
        self.before_step = before_step  # test hook to simulate a process crash
        self.graph = self._build()

    # ---------- public API ----------
    def run(self, application_id: UUID) -> WorkflowOutcome:
        """Start or resume. Safe to call repeatedly (idempotent)."""
        svc = self.svc
        app, _ = svc.repos.applications.get(application_id)
        if app.status is S.DRAFT:
            svc.lifecycle.transition(application_id, S.SUBMITTED, SYSTEM)
        elif app.status is S.FAILED:
            svc.lifecycle.transition(application_id, S.SUBMITTED, SYSTEM, "retry after failure")
        app, _ = svc.repos.applications.get(application_id)
        loaded = svc.checkpoints.load(application_id)
        if app.status not in RUNNABLE:
            return WorkflowOutcome(application_id, app.status, loaded[0] if loaded else None, False)
        cp = loaded[0] if loaded else WorkflowCheckpoint(
            application_id=str(application_id), correlation_id=str(uuid4())
        )  # fmt: skip
        if cp.status != "running":
            cp = cp.model_copy(update={"status": "running", "last_error": "", "note": ""})
        svc.checkpoints.save(cp)
        self.graph.invoke(
            {
                "application_id": str(application_id),
                "correlation_id": cp.correlation_id,
                "route": "",
            }
        )
        final, _ = svc.repos.applications.get(application_id)
        loaded = svc.checkpoints.load(application_id)
        return WorkflowOutcome(application_id, final.status, loaded[0] if loaded else None, True)

    def mermaid(self) -> str:
        return self.graph.get_graph().draw_mermaid()

    # ---------- helpers ----------
    def _ensure(self, aid: UUID, target: ApplicationStatus) -> None:
        """Advance along the pipeline to ``target``; never moves backwards."""
        app, _ = self.svc.repos.applications.get(aid)
        if app.status not in PIPELINE or app.status is target:
            return
        i, j = PIPELINE.index(app.status), PIPELINE.index(target)
        for nxt in PIPELINE[i + 1 : j + 1]:
            self.svc.lifecycle.transition(aid, nxt, SYSTEM, "workflow")

    def _case(self, aid: UUID):
        r = self.svc.repos
        app, _ = r.applications.get(aid)
        applicant = r.applicants.get(app.applicant_id)
        return (
            applicant,
            app,
            r.case_data.get_credit_report(app.applicant_id),
            r.case_data.get_income_assessment(app.applicant_id),
        )

    def _agent(self, agent, aid: UUID, corr: str, inp):
        res = self.svc.runner.run(agent, aid, corr, inp)
        if not res.ok:
            raise StepFailedError(f"{agent.name.value}: {res.execution.error}")
        return res.output

    def _wrap(self, step: str, fn: Callable[[UUID, str, WorkflowCheckpoint], str]):
        def node(state: WorkflowState) -> dict:
            aid = UUID(state["application_id"])
            cp, _ = self.svc.checkpoints.load(aid)
            if step in SKIPPABLE and step in cp.completed:
                return {"route": cp.routes[step]}
            if self.before_step:
                self.before_step(step)  # may raise BaseException to simulate a crash
            try:
                route = fn(aid, state["correlation_id"], cp)
            except Exception as exc:  # noqa: BLE001 - any failure takes the safe path
                cp = self.svc.checkpoints.load(aid)[0]
                self.svc.checkpoints.save(
                    cp.model_copy(update={"last_error": f"{step}: {safe_error(exc)}"})
                )
                return {"route": "fail"}
            if step in SKIPPABLE:
                cp = self.svc.checkpoints.load(aid)[0]
                cp.completed.append(step)
                cp.routes[step] = route
                self.svc.checkpoints.save(cp)
            return {"route": route}

        return node

    def _update_cp(self, aid: UUID, **changes) -> None:
        cp = self.svc.checkpoints.load(aid)[0]
        self.svc.checkpoints.save(cp.model_copy(update=changes))

    # ---------- nodes ----------
    def _onboarding(self, aid, corr, cp) -> str:
        svc = self.svc
        applicant, app, credit, income = self._case(aid)
        self._ensure(aid, S.VALIDATING)
        inp = OnboardingInput(
            applicant=applicant,
            application=app,
            known_product_ids=sorted(svc.products),
            # with integrations, bureau/income evidence is fetched later in the pipeline
            has_credit_report=credit is not None or svc.integrations is not None,
            has_income_assessment=income is not None or svc.integrations is not None,
            as_of_year=svc.clock().year,
        )
        out: OnboardingResult = self._agent(svc.onboarding, aid, corr, inp)
        svc.repos.case_data.put_assessment(aid, "onboarding", out)
        if not out.complete:
            codes = ",".join(sorted({f.code for f in out.findings if f.severity == "error"}))
            self._update_cp(aid, note=f"onboarding incomplete: {codes}")
            return "manual"
        self._ensure(aid, S.ASSESSMENT_IN_PROGRESS)
        return "ok"

    # ---- Phase 3 stages (only wired when integrations are configured) ----
    def _documents(self, aid, corr, cp) -> str:
        svc = self.svc
        applicant, *_ = self._case(aid)
        stored = svc.repos.documents.list_for_application(aid)
        inp = DocumentIntelligenceInput(
            documents=[
                DocumentInput(
                    document_id=str(d.document_id),
                    filename=d.safe_name,
                    content_b64=base64.b64encode(raw).decode("ascii"),
                )
                for d, raw in stored
            ],
            required_types=list(svc.required_documents),
            applicant_name=applicant.full_name,
            declared_income=applicant.gross_monthly_income,
            income_tolerance=svc.policy.income_tolerance_pct,
            applicant_dob=applicant.date_of_birth,
            applicant_employer=applicant.employer_name,
            as_of=svc.clock().date(),
            max_document_age_days=svc.policy.document_max_age_days,
        )
        out: DocumentIntelligenceResult = self._agent(svc.document_agent, aid, corr, inp)
        svc.repos.case_data.put_assessment(aid, "documents", out)
        if not out.complete:
            self._update_cp(aid, note="documents: " + ",".join(out.issue_codes))
            return "manual"
        return "ok"

    def _verification(self, aid, corr, cp) -> str:
        """Fan out the four independent simulated checks in parallel; persist sequentially."""
        svc = self.svc
        applicant, *_ = self._case(aid)
        self._ensure(aid, S.ASSESSMENT_IN_PROGRESS)
        suite, req = svc.integrations, requests_for(applicant, corr)
        outcomes = svc.gateway.call_many(
            [
                (suite.identity, req["identity"]),
                (suite.screening, req["screening"]),
                (suite.bureau, req["bureau"]),
                (suite.income, req["income"]),
            ],
            aid,
        )
        summary = VerificationSummary(
            entries={
                k: entry_from(o)
                for k, o in zip(
                    ("identity", "screening", "bureau", "income"), outcomes, strict=True
                )
            }
        )
        svc.repos.case_data.put_assessment(aid, "verification", summary)
        return "ok"

    def _summary(self, aid) -> VerificationSummary:
        got = self.svc.repos.case_data.get_assessment(aid, "verification", VerificationSummary)
        if got is None:
            raise StepFailedError("verification results are missing")
        return got

    def _kyc(self, aid, corr, cp) -> str:
        svc = self.svc
        e = self._summary(aid).entries
        inp = KYCInput(
            identity_status=e["identity"].status,
            identity_error=e["identity"].error_class,
            screening_status=e["screening"].status,
            screening_error=e["screening"].error_class,
            provenance=[e["identity"].provenance, e["screening"].provenance],
        )
        out: KYCComplianceResult = self._agent(svc.kyc, aid, corr, inp)
        svc.repos.case_data.put_assessment(aid, "kyc", out)
        note = "kyc/compliance: " + ",".join(out.reasons)
        if out.route == "continue":
            return "ok"
        self._update_cp(aid, note=note)
        if out.route == "block":
            self._ensure(aid, S.ASSESSMENT_IN_PROGRESS)
            svc.lifecycle.transition(aid, S.POLICY_INELIGIBLE, SYSTEM, "simulated compliance block")
        return out.route

    def _bureau_inputs(self, aid):
        svc = self.svc
        applicant, *_ = self._case(aid)
        entry = self._summary(aid).entries["bureau"]
        got = svc.gateway.lookup(
            svc.integrations.bureau, requests_for(applicant, "x")["bureau"], aid
        )
        if got is None:
            raise StepFailedError(f"credit bureau unresolved: {entry.error_class}")
        return applicant, got

    def _credit(self, aid, corr, cp) -> str:
        applicant, _, credit, _ = self._case(aid)
        issues: list[str] = []
        prov: list[str] = []
        if self.svc.integrations:
            applicant, got = self._bureau_inputs(aid)
            issues, prov = got.response.consistency_issues(), [got.provenance]
            credit = None if issues else credit_report_from(applicant, got.response)
            if credit:
                self.svc.repos.case_data.put_credit_report(credit)
        out: CreditAssessmentResult = self._agent(
            self.svc.credit,
            aid,
            corr,
            CreditInput(
                applicant_id=applicant.applicant_id,
                credit_report=credit,
                bureau_issues=issues,
                provenance=prov,
            ),
        )
        self.svc.repos.case_data.put_assessment(aid, "credit_assessment", out)
        if not out.data_available:
            self._update_cp(aid, note="credit data missing: " + ",".join(out.missing))
            return "manual"
        return "ok"

    def _affordability(self, aid, corr, cp) -> str:
        svc = self.svc
        applicant, app, credit, income = self._case(aid)
        verification, prov = "not_applicable", []
        if svc.integrations:
            entry = self._summary(aid).entries["income"]
            got = svc.gateway.lookup(
                svc.integrations.income, requests_for(applicant, "x")["income"], aid
            )
            if got is None:
                raise StepFailedError(f"income verification unresolved: {entry.error_class}")
            prov = [got.provenance]
            income = income_from(applicant, got.response, svc.policy.min_stable_employment_months)
            if income:
                svc.repos.case_data.put_income_assessment(income)
                verification = "verified"
            else:
                verification = "mismatch" if got.response.status == "mismatch" else "unverified"
        inp = AffordabilityInput(
            application=app,
            product=svc.products[app.product_id],
            income=income,
            credit_report=credit,
            max_dbr=svc.policy.max_dbr,
            income_verification=verification,
            provenance=prov,
        )
        out: AffordabilityResult = self._agent(svc.affordability, aid, corr, inp)
        svc.repos.case_data.put_assessment(aid, "affordability", out)
        if not out.computable:
            self._update_cp(aid, note=f"affordability not computable: {out.reason}")
            return "manual"
        return "ok"

    def _policy(self, aid, corr, cp) -> str:
        svc = self.svc
        applicant, app, credit, income = self._case(aid)
        ev = evaluate_policy(
            applicant=applicant,
            application=app,
            product=svc.products[app.product_id],
            credit=credit,
            income=income,
            policy=svc.policy,
            as_of=svc.clock().date(),
        )
        with svc.repos.db.transaction():
            svc.repos.case_data.put_assessment(aid, "policy_evaluation", ev)
            svc.audit.record(
                AuditEventType.POLICY_EVALUATED,
                SYSTEM,
                aid,
                {
                    "policy_version": ev.policy_version,
                    "hard_failures": [f.rule_id for f in ev.hard_failures],
                    "referrals": [f.rule_id for f in ev.referrals],
                },
            )
            if not ev.eligible_under_policy:
                svc.lifecycle.transition(aid, S.POLICY_INELIGIBLE, SYSTEM, "policy hard failure")
                return "ineligible"
            self._ensure(aid, S.PENDING_UNDERWRITING)
        return "eligible"

    def _underwriting(self, aid, corr, cp) -> str:
        svc, r = self.svc, self.svc.repos
        applicant, app, credit, income = self._case(aid)
        fp = current_fingerprint(r, aid)
        latest = r.recommendations.latest(aid)
        status = r.applications.get(aid)[0].status
        if status is S.PENDING_HUMAN_REVIEW and latest and latest.application_fingerprint == fp:
            return "ok"  # already completed before a crash; do not issue a duplicate
        inp = UnderwritingInput(
            application_id=aid,
            policy=r.case_data.get_assessment(aid, "policy_evaluation", PolicyEvaluation),
            credit=r.case_data.get_assessment(aid, "credit_assessment", CreditAssessmentResult),
            affordability=r.case_data.get_assessment(aid, "affordability", AffordabilityResult),
            fingerprint=fp,
        )
        out: UnderwritingOutput = self._agent(svc.underwriting, aid, corr, inp)
        with r.db.transaction():
            rec = r.recommendations.add(
                UnderwritingRecommendation(
                    recommendation_id=uuid4(),
                    application_id=aid,
                    outcome=out.outcome,
                    debt_burden_ratio=out.debt_burden_ratio,
                    rationale=out.rationale,
                    policy_version=svc.policy.policy_version,
                    created_at=svc.clock(),
                    application_fingerprint=fp,
                    evidence_refs=out.evidence_refs,
                )
            )
            svc.audit.record(
                AuditEventType.RECOMMENDATION_ISSUED,
                agent_principal(svc.underwriting.name),
                aid,
                {
                    "recommendation_id": str(rec.recommendation_id),
                    "version": rec.version,
                    "outcome": rec.outcome.value,
                },
            )
            self._ensure(aid, S.PENDING_HUMAN_REVIEW)
        return "ok"

    def _human_queue(self, aid, corr, cp) -> str:
        if cp.status != "awaiting_human":
            self._update_cp(aid, status="awaiting_human")
            self.svc.audit.record(
                AuditEventType.WORKFLOW_CHECKPOINT, SYSTEM, aid, {"queue": "human_review"}
            )
        return "done"

    def _manual(self, aid, corr, cp) -> str:
        app, _ = self.svc.repos.applications.get(aid)
        if app.status is not S.RETURNED_FOR_INFORMATION:
            self.svc.lifecycle.transition(
                aid, S.RETURNED_FOR_INFORMATION, SYSTEM, "information needed"
            )
        self._update_cp(aid, status="needs_information")
        return "done"

    def _ineligible(self, aid, corr, cp) -> str:
        self._update_cp(aid, status="ineligible")
        return "done"

    def _failure(self, aid, corr, cp) -> str:
        app, _ = self.svc.repos.applications.get(aid)
        if app.status is S.SUBMITTED:  # SUBMITTED cannot fail directly; it must enter validation
            self._ensure(aid, S.VALIDATING)
        if app.status is not S.FAILED:
            self.svc.lifecycle.transition(aid, S.FAILED, SYSTEM, "safe failure path")
        self._update_cp(aid, status="failed")
        return "done"

    def _chain_ok(self, aid: UUID) -> bool:
        """Verify the audit segment from this application's first event to the head."""
        events = self.svc.repos.audit.list(aid)
        first = events[0].sequence if events else 1
        return verify_chain(self.svc.repos.db, start_sequence=first).ok

    def _governance(self, aid, corr, cp) -> str:
        svc, r = self.svc, self.svc.repos
        cp = svc.checkpoints.load(aid)[0]
        app, _ = r.applications.get(aid)
        policy = r.case_data.get_assessment(aid, "policy_evaluation", PolicyEvaluation)
        rec = r.recommendations.latest(aid)
        inp = GovernanceInput(
            application_id=aid,
            status=app.status,
            completed_steps=sorted(cp.completed),
            executions=[
                ExecutionDigest(
                    agent=e.agent.value, status=e.status.value, retry_count=e.retry_count
                )
                for e in r.executions.list_for_application(aid)
                if e.status
                in {ExecutionStatus.SUCCEEDED, ExecutionStatus.FAILED, ExecutionStatus.TIMED_OUT}
                and e.agent != svc.governance.name
            ],
            has_policy_evaluation=policy is not None,
            policy_eligible=policy.eligible_under_policy if policy else None,
            has_recommendation=rec is not None,
            recommendation_current=(rec.application_fingerprint == current_fingerprint(r, aid))
            if rec
            else None,
            decision_count=len(r.approvals.for_application(aid)),
            audit_chain_ok=self._chain_ok(aid),
        )
        res = svc.runner.run(svc.governance, aid, cp.correlation_id, inp)
        if res.ok and not res.deduplicated:
            svc.audit.record(
                AuditEventType.GOVERNANCE_CHECK,
                agent_principal(svc.governance.name),
                aid,
                {"ok": res.output.ok, "findings": [f.code for f in res.output.findings]},
            )
        if res.ok:
            self._update_cp(aid, governance_ok=res.output.ok)
        return "done"

    # ---------- graph ----------
    def _build(self):
        g = StateGraph(WorkflowState)
        steps = {
            "onboarding": self._onboarding,
            "documents": self._documents,
            "verification": self._verification,
            "kyc": self._kyc,
            "credit": self._credit,
            "affordability": self._affordability,
            "policy": self._policy,
            "underwriting": self._underwriting,
            "human_review_queue": self._human_queue,
            "manual_action": self._manual,
            "ineligible_end": self._ineligible,
            "safe_failure": self._failure,
            "governance": self._governance,
        }
        phase3 = self.svc.integrations is not None
        for name, fn in steps.items():
            if name in {"documents", "verification", "kyc"} and not phase3:
                continue  # legacy mode: Phase 2 graph shape is unchanged
            g.add_node(name, self._wrap(name, fn))
        route = lambda s: s["route"]  # noqa: E731
        g.add_edge(START, "onboarding")
        fail = {"fail": "safe_failure"}
        g.add_conditional_edges(
            "onboarding",
            route,
            {"ok": "documents" if phase3 else "credit", "manual": "manual_action", **fail},
        )
        if phase3:
            g.add_conditional_edges(
                "documents", route, {"ok": "verification", "manual": "manual_action", **fail}
            )
            g.add_conditional_edges("verification", route, {"ok": "kyc", **fail})
            g.add_conditional_edges(
                "kyc",
                route,
                {
                    "ok": "credit",
                    "manual": "manual_action",
                    "block": "ineligible_end",
                    "retry": "safe_failure",
                    **fail,
                },
            )
        g.add_conditional_edges(
            "credit", route, {"ok": "affordability", "manual": "manual_action", **fail}
        )
        g.add_conditional_edges(
            "affordability", route, {"ok": "policy", "manual": "manual_action", **fail}
        )
        g.add_conditional_edges(
            "policy", route, {"eligible": "underwriting", "ineligible": "ineligible_end", **fail}
        )
        g.add_conditional_edges("underwriting", route, {"ok": "human_review_queue", **fail})
        for terminal in ("human_review_queue", "manual_action", "ineligible_end", "safe_failure"):
            g.add_edge(terminal, "governance")
        g.add_edge("governance", END)
        return g.compile()
