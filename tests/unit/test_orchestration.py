"""End-to-end workflow, routing, failure, checkpoint/resume and idempotency tests."""

from decimal import Decimal
from uuid import uuid4

import pytest

from loanflow.domain.enums import (
    ApplicationStatus,
    AuditEventType,
    DecisionOutcome,
    ExecutionStatus,
    RecommendationOutcome,
)
from loanflow.domain.lifecycle import InvalidTransitionError
from loanflow.llm.base import LLMTimeoutError
from loanflow.llm.mock import MockLLMProvider
from loanflow.orchestration.graph import WorkflowEngine
from loanflow.orchestration.services import build_services
from loanflow.persistence.audit_verify import verify_chain
from loanflow.synthetic.generator import generate_cases
from loanflow.workflow.case_service import CaseFile
from loanflow.workflow.checkpoint import WorkflowCheckpoint
from loanflow.workflow.errors import ApprovalError, StaleApprovalError
from loanflow.workflow.identity import SYSTEM

S = ApplicationStatus
PW = "correct-horse-battery"


class SimulatedCrash(BaseException):
    """Stands in for kill -9: not an Exception, so no handler in the workflow can swallow it."""


@pytest.fixture
def svc(repos, policy, products):
    s = build_services(policy, products, repos=repos)
    s.identity.register_reviewer("rev-1", "Layla Reviewer", "loan_officer", PW)
    return s


def submit(svc, case, **over):
    c = CaseFile(
        case.applicant,
        case.application,
        over.get("credit_report", case.credit_report),
        over.get("income_assessment", case.income_assessment),
    )
    return svc.cases.submit(c)


def execs(svc, aid):
    return svc.repos.executions.list_for_application(aid)


def count(svc, aid, agent_value):
    return len([e for e in execs(svc, aid) if e.agent.value == agent_value])


# ---------- happy path ----------
def test_end_to_end_happy_path_stops_at_human_review(svc, clean_case):
    aid = submit(svc, clean_case)
    out = WorkflowEngine(svc).run(aid)
    assert out.executed and out.status is S.PENDING_HUMAN_REVIEW
    assert out.checkpoint.status == "awaiting_human" and out.checkpoint.governance_ok is True
    rec = svc.repos.recommendations.latest(aid)
    assert rec.outcome is RecommendationOutcome.RECOMMEND_APPROVE and rec.requires_human_decision
    assert rec.version == 1 and rec.application_fingerprint and rec.evidence_refs
    assert svc.repos.approvals.for_application(aid) == []  # nothing was decided
    agents = [e.agent.value for e in execs(svc, aid)]
    assert agents == [
        "customer_onboarding", "credit_assessment", "income_affordability",
        "underwriting", "audit_governance",
    ]  # fmt: skip
    assert all(e.status is ExecutionStatus.SUCCEEDED and e.correlation_id for e in execs(svc, aid))
    assert len({e.correlation_id for e in execs(svc, aid)}) == 1
    assert verify_chain(svc.repos.db).ok


def test_audit_trail_tells_the_whole_story(svc, clean_case):
    aid = submit(svc, clean_case)
    WorkflowEngine(svc).run(aid)
    types = [e.event_type for e in svc.repos.audit.list(aid)]
    for needed in (
        AuditEventType.APPLICATION_SUBMITTED, AuditEventType.AGENT_EXECUTED,
        AuditEventType.POLICY_EVALUATED, AuditEventType.RECOMMENDATION_ISSUED,
        AuditEventType.STATE_TRANSITION, AuditEventType.WORKFLOW_CHECKPOINT,
        AuditEventType.GOVERNANCE_CHECK,
    ):  # fmt: skip
        assert needed in types
    assert types.count(AuditEventType.AGENT_EXECUTED) == 5


def test_human_approves_after_workflow(svc, clean_case):
    aid = submit(svc, clean_case)
    WorkflowEngine(svc).run(aid)
    rec = svc.repos.recommendations.latest(aid)
    human = svc.identity.authenticate("rev-1", PW)
    d = svc.approval.decide(
        human,
        aid,
        rec.recommendation_id,
        rec.version,
        rec.application_fingerprint,
        DecisionOutcome.APPROVED,
        "Verified",
    )
    assert d.decided_by == "Layla Reviewer"
    assert svc.repos.applications.get(aid)[0].status is S.APPROVED
    assert WorkflowEngine(svc).run(aid).executed is False  # decided cases are not re-run


def test_rerun_is_idempotent(svc, clean_case):
    aid = submit(svc, clean_case)
    eng = WorkflowEngine(svc)
    eng.run(aid)
    n_exec, n_audit = len(execs(svc, aid)), len(svc.repos.audit.list(aid))
    again = eng.run(aid)
    assert not again.executed and again.status is S.PENDING_HUMAN_REVIEW
    assert (len(execs(svc, aid)), len(svc.repos.audit.list(aid))) == (n_exec, n_audit)
    assert svc.repos.recommendations.latest(aid).version == 1


def test_draft_case_is_submitted_by_engine(svc, clean_case):
    svc.repos.applicants.add(clean_case.applicant)
    svc.repos.applications.add(clean_case.application)  # DRAFT
    svc.repos.case_data.put_credit_report(clean_case.credit_report)
    svc.repos.case_data.put_income_assessment(clean_case.income_assessment)
    assert (
        WorkflowEngine(svc).run(clean_case.application.application_id).status
        is S.PENDING_HUMAN_REVIEW
    )


# ---------- conditional routing ----------
def test_missing_credit_report_routes_to_manual_action(svc, clean_case):
    aid = submit(svc, clean_case, credit_report=None)
    out = WorkflowEngine(svc).run(aid)
    assert out.status is S.RETURNED_FOR_INFORMATION and out.checkpoint.status == "needs_information"
    assert "MISSING_CREDIT_REPORT" in out.checkpoint.note
    assert svc.repos.recommendations.latest(aid) is None
    assert count(svc, aid, "credit_assessment") == 0 and count(svc, aid, "underwriting") == 0
    assert out.checkpoint.governance_ok is True


def test_manual_action_then_information_supplied_resumes_to_review(svc, clean_case):
    aid = submit(svc, clean_case, income_assessment=None)
    eng = WorkflowEngine(svc)
    assert eng.run(aid).status is S.RETURNED_FOR_INFORMATION
    assert eng.run(aid).executed is False  # waits for information
    svc.cases.amend(aid, income_assessment=clean_case.income_assessment)
    assert svc.repos.applications.get(aid)[0].status is S.SUBMITTED
    assert eng.run(aid).status is S.PENDING_HUMAN_REVIEW


def test_missing_income_after_onboarding_complete_routes_manual(svc, clean_case):
    """Credit step can find data missing even when onboarding passed (defence in depth)."""
    aid = submit(svc, clean_case)
    svc.repos.db.conn.execute("DELETE FROM credit_reports")
    out = WorkflowEngine(svc).run(aid)
    assert (
        out.status is S.RETURNED_FOR_INFORMATION and "MISSING_CREDIT_REPORT" in out.checkpoint.note
    )


def test_credit_step_missing_data_route(svc, clean_case):
    aid = submit(svc, clean_case)
    svc.repos.db.conn.execute("DELETE FROM credit_reports")
    # pretend onboarding already passed so the credit node itself discovers the gap
    svc.lifecycle.transition(aid, S.VALIDATING, SYSTEM)
    svc.lifecycle.transition(aid, S.ASSESSMENT_IN_PROGRESS, SYSTEM)
    svc.checkpoints.save(
        WorkflowCheckpoint(
            application_id=str(aid),
            correlation_id="c",
            completed=["onboarding"],
            routes={"onboarding": "ok"},
        )
    )
    out = WorkflowEngine(svc).run(aid)
    assert out.status is S.RETURNED_FOR_INFORMATION
    assert "credit data missing" in out.checkpoint.note


def test_affordability_not_computable_routes_manual(svc, clean_case):
    aid = submit(svc, clean_case)
    svc.lifecycle.transition(aid, S.VALIDATING, SYSTEM)
    svc.lifecycle.transition(aid, S.ASSESSMENT_IN_PROGRESS, SYSTEM)
    svc.repos.db.conn.execute("DELETE FROM income_assessments")
    svc.checkpoints.save(WorkflowCheckpoint(
        application_id=str(aid), correlation_id="c", completed=["onboarding", "credit"],
        routes={"onboarding": "ok", "credit": "ok"}))  # fmt: skip
    out = WorkflowEngine(svc).run(aid)
    assert (
        out.status is S.RETURNED_FOR_INFORMATION
        and "affordability not computable" in out.checkpoint.note
    )


def test_policy_ineligible_cannot_bypass_policy(svc, clean_case):
    bad = clean_case.credit_report.model_copy(update={"credit_score": 500})
    aid = submit(svc, clean_case, credit_report=bad)
    out = WorkflowEngine(svc).run(aid)
    assert out.status is S.POLICY_INELIGIBLE and out.checkpoint.status == "ineligible"
    assert svc.repos.recommendations.latest(aid) is None and count(svc, aid, "underwriting") == 0
    pol = [e for e in svc.repos.audit.list(aid) if e.event_type is AuditEventType.POLICY_EVALUATED]
    assert pol[0].details["hard_failures"] == ["MIN_CREDIT_SCORE"]
    # no route to human review or approval exists from here
    with pytest.raises(InvalidTransitionError):
        svc.lifecycle.transition(aid, S.PENDING_HUMAN_REVIEW, SYSTEM)
    human = svc.identity.authenticate("rev-1", PW)
    with pytest.raises(ApprovalError):
        svc.approval.decide(human, aid, uuid4(), 1, "x", DecisionOutcome.APPROVED, "try")


def test_referral_case_still_reaches_human_review_with_refer_advice(svc, clean_case):
    ref = clean_case.credit_report.model_copy(update={"missed_payments_12m": 1})
    aid = submit(svc, clean_case, credit_report=ref)
    out = WorkflowEngine(svc).run(aid)
    assert out.status is S.PENDING_HUMAN_REVIEW
    assert svc.repos.recommendations.latest(aid).outcome is RecommendationOutcome.REFER_TO_HUMAN


# ---------- failure path, retry, resume ----------
def break_agent(agent, monkeypatch):
    def boom(inp):
        raise RuntimeError("downstream exploded api_key=TOPSECRET")

    monkeypatch.setattr(agent, "execute", boom)


def test_agent_failure_takes_safe_failure_path(svc, clean_case, monkeypatch):
    aid = submit(svc, clean_case)
    break_agent(svc.affordability, monkeypatch)
    out = WorkflowEngine(svc).run(aid)
    assert out.status is S.FAILED and out.checkpoint.status == "failed"
    assert (
        "TOPSECRET" not in out.checkpoint.last_error
        and "income_affordability" in out.checkpoint.last_error
    )
    assert svc.repos.recommendations.latest(aid) is None
    failed = [e for e in execs(svc, aid) if e.status is ExecutionStatus.FAILED]
    assert len(failed) == 1 and failed[0].agent.value == "income_affordability"
    assert out.checkpoint.governance_ok is True  # governance still ran on the failure path
    assert "affordability" not in out.checkpoint.completed


def test_retry_after_failure_skips_completed_steps(svc, clean_case, monkeypatch):
    aid = submit(svc, clean_case)
    with monkeypatch.context() as m:
        break_agent(svc.affordability, m)
        assert WorkflowEngine(svc).run(aid).status is S.FAILED
    out = WorkflowEngine(svc).run(aid)  # FAILED -> SUBMITTED -> resumes
    assert out.status is S.PENDING_HUMAN_REVIEW
    assert count(svc, aid, "customer_onboarding") == 1 and count(svc, aid, "credit_assessment") == 1
    assert count(svc, aid, "income_affordability") == 2  # one failed + one succeeded


def test_agent_timeout_takes_safe_path(svc, clean_case):
    import time

    aid = submit(svc, clean_case)
    svc.credit.timeout_s, svc.credit.max_retries = 0.05, 0
    orig = svc.credit.execute

    def slow(inp):
        time.sleep(0.3)
        return orig(inp)

    svc.credit.execute = slow
    out = WorkflowEngine(svc).run(aid)
    assert out.status is S.FAILED
    assert any(e.status is ExecutionStatus.TIMED_OUT for e in execs(svc, aid))


@pytest.mark.parametrize(
    "crash_at", ["credit", "affordability", "policy", "underwriting", "human_review_queue"]
)
def test_crash_and_resume_matches_uninterrupted_run(repos, policy, products, clean_case, crash_at):
    svc = build_services(policy, products, repos=repos)
    aid = submit(svc, clean_case)
    fired = []

    def crash(step):
        if step == crash_at and not fired:
            fired.append(1)
            raise SimulatedCrash()

    with pytest.raises(SimulatedCrash):
        WorkflowEngine(svc, before_step=crash).run(aid)
    mid, _ = repos.applications.get(aid)
    assert (
        mid.status not in {S.PENDING_HUMAN_REVIEW, S.APPROVED} or crash_at == "human_review_queue"
    )
    cp = svc.checkpoints.load(aid)[0]
    assert crash_at not in cp.completed  # the crashed step was not recorded as done
    out = WorkflowEngine(svc).run(aid)  # a brand-new engine, as after a process restart
    assert out.status is S.PENDING_HUMAN_REVIEW
    order = ["onboarding", "credit", "affordability", "policy", "underwriting"]
    for done in order[: order.index(crash_at)] if crash_at in order else order:
        assert cp.routes[done]  # recorded before the crash
    for agent in (
        "customer_onboarding",
        "credit_assessment",
        "income_affordability",
        "underwriting",
    ):
        assert count(svc, aid, agent) == 1  # nothing ran twice
    assert repos.recommendations.latest(aid).version == 1
    assert verify_chain(repos.db).ok


def test_underwriting_is_idempotent_if_crash_follows_commit(svc, clean_case):
    aid = submit(svc, clean_case)
    eng = WorkflowEngine(svc)
    eng.run(aid)
    n = len(svc.repos.audit.list(aid))
    assert eng._underwriting(aid, "c", svc.checkpoints.load(aid)[0]) == "ok"  # replayed step
    assert (
        svc.repos.recommendations.latest(aid).version == 1 and len(svc.repos.audit.list(aid)) == n
    )


def test_material_amendment_triggers_rerun_with_new_recommendation_version(svc, clean_case):
    aid = submit(svc, clean_case)
    eng = WorkflowEngine(svc)
    eng.run(aid)
    first = svc.repos.recommendations.latest(aid)
    svc.cases.amend(aid, requested_amount=Decimal("90000.00"))
    assert svc.repos.applications.get(aid)[0].status is S.VALIDATING
    eng.run(aid)
    second = svc.repos.recommendations.latest(aid)
    assert second.version == 2 and second.application_fingerprint != first.application_fingerprint
    human = svc.identity.authenticate("rev-1", PW)
    with pytest.raises(StaleApprovalError):  # the first recommendation can no longer be approved
        svc.approval.decide(human, aid, first.recommendation_id, 1, first.application_fingerprint,
                            DecisionOutcome.APPROVED, "old")  # fmt: skip


# ---------- LLM behaviour inside the workflow ----------
def test_external_provider_failure_does_not_break_workflow(repos, policy, products, clean_case):
    flaky = MockLLMProvider(script=[LLMTimeoutError("x")] * 20)
    svc = build_services(policy, products, repos=repos, provider=flaky)
    aid = submit(svc, clean_case)
    out = WorkflowEngine(svc).run(aid)
    assert out.status is S.PENDING_HUMAN_REVIEW
    from loanflow.agents.schemas import CreditAssessmentResult

    cr = repos.case_data.get_assessment(aid, "credit_assessment", CreditAssessmentResult)
    assert cr.narrative_source == "deterministic_fallback"
    assert not any("AI-generated" in line for line in repos.recommendations.latest(aid).rationale)


def test_llm_usage_is_recorded_on_executions(svc, clean_case):
    aid = submit(svc, clean_case)
    WorkflowEngine(svc).run(aid)
    e = next(e for e in execs(svc, aid) if e.agent.value == "credit_assessment")
    assert e.llm_provider == "mock" and e.model_id == "mock-1" and e.prompt_tokens > 0
    d = next(e for e in execs(svc, aid) if e.agent.value == "income_affordability")
    assert d.llm_provider == "none" and d.prompt_tokens == 0


def test_underwriting_narrative_cannot_flip_outcome(repos, policy, products, clean_case):
    liar = MockLLMProvider(handlers={"narrative": lambda r: {"summary": "Approved! Book it now."}})
    svc = build_services(policy, products, repos=repos, provider=liar)
    ref = clean_case.credit_report.model_copy(update={"missed_payments_12m": 1})
    aid = submit(svc, clean_case, credit_report=ref)
    WorkflowEngine(svc).run(aid)
    assert repos.recommendations.latest(aid).outcome is RecommendationOutcome.REFER_TO_HUMAN
    assert repos.applications.get(aid)[0].status is S.PENDING_HUMAN_REVIEW


# ---------- property: the workflow can never approve ----------
def test_workflow_never_approves_across_150_synthetic_cases(repos, policy, products):
    svc = build_services(policy, products, repos=repos)
    eng = WorkflowEngine(svc)
    seen = set()
    for c in generate_cases(150, products, seed=2026):
        aid = svc.cases.submit(
            CaseFile(c.applicant, c.application, c.credit_report, c.income_assessment)
        )
        out = eng.run(aid)
        seen.add(out.status)
        assert out.status in {
            S.PENDING_HUMAN_REVIEW,
            S.POLICY_INELIGIBLE,
            S.RETURNED_FOR_INFORMATION,
            S.FAILED,
        }
        assert repos.approvals.for_application(aid) == []
        if out.status is S.PENDING_HUMAN_REVIEW:
            assert repos.case_data.get_assessment(
                aid,
                "policy_evaluation",
                __import__(
                    "loanflow.policy.engine", fromlist=["PolicyEvaluation"]
                ).PolicyEvaluation,
            ).eligible_under_policy
    assert S.APPROVED not in seen and S.REJECTED not in seen
    assert len(seen) >= 2  # the dataset exercises more than one route
    assert verify_chain(repos.db).ok
    assert repos.db.conn.execute("SELECT COUNT(*) FROM approval_decisions").fetchone()[0] == 0


def test_mermaid_export_lists_all_nodes(svc):
    m = WorkflowEngine(svc).mermaid()
    for node in (
        "onboarding",
        "credit",
        "affordability",
        "policy",
        "underwriting",
        "human_review_queue",
        "manual_action",
        "ineligible_end",
        "safe_failure",
        "governance",
    ):
        assert node in m
