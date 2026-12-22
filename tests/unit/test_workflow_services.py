"""State machine services, approval boundary, impersonation and stale-approval tests."""

from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

import pytest

from loanflow.domain.enums import (
    ActorType,
    AgentName,
    ApplicationStatus,
    AuditEventType,
    DecisionOutcome,
    RecommendationOutcome,
)
from loanflow.domain.fingerprint import material_fingerprint
from loanflow.domain.lifecycle import InvalidTransitionError, UnauthorizedTransitionError
from loanflow.domain.models import UnderwritingRecommendation
from loanflow.persistence.audit_verify import verify_chain
from loanflow.policy.engine import evaluate_policy
from loanflow.timeutil import now_dubai
from loanflow.workflow.approval import ApprovalService
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.case_service import CaseFile, CaseService
from loanflow.workflow.errors import (
    AccessDeniedError,
    ApprovalError,
    DecisionRequiresApprovalServiceError,
    StaleApprovalError,
)
from loanflow.workflow.identity import SYSTEM, IdentityService, Principal, agent_principal
from loanflow.workflow.lifecycle_service import LifecycleService
from tests.conftest import AS_OF

S = ApplicationStatus


@dataclass
class Env:
    repos: object
    identity: IdentityService
    audit: AuditLogger
    lifecycle: LifecycleService
    approval: ApprovalService
    cases: CaseService
    case: object
    aid: object
    officer: Principal


@pytest.fixture
def env(repos, clean_case, products, policy):
    identity = IdentityService(secret=b"test-secret-not-for-production-use")
    identity.register_reviewer("rev-1", "Layla Reviewer", "loan_officer", "correct-horse-battery")
    identity.register_reviewer("aud-1", "Omar Auditor", "auditor", "auditor-credential-1")
    audit = AuditLogger(repos.audit)
    lifecycle = LifecycleService(repos, identity, audit)
    approval = ApprovalService(repos, identity, lifecycle, audit)
    cases = CaseService(repos, lifecycle, audit)
    aid = cases.submit(
        CaseFile(
            clean_case.applicant,
            clean_case.application,
            clean_case.credit_report,
            clean_case.income_assessment,
        )
    )
    return Env(
        repos,
        identity,
        audit,
        lifecycle,
        approval,
        cases,
        clean_case,
        aid,
        identity.authenticate("rev-1", "correct-horse-battery"),
    )


def to_review(env, products, policy, outcome=RecommendationOutcome.RECOMMEND_APPROVE):
    """Drive the case to PENDING_HUMAN_REVIEW with a stored recommendation and policy result."""
    c, r = env.case, env.repos
    for s in (S.VALIDATING, S.ASSESSMENT_IN_PROGRESS):
        env.lifecycle.transition(env.aid, s, SYSTEM)
    ev = evaluate_policy(
        applicant=c.applicant,
        application=c.application,
        product=products["PL-STD"],
        credit=c.credit_report,
        income=c.income_assessment,
        policy=policy,
        as_of=AS_OF,
    )
    r.case_data.put_assessment(env.aid, "policy_evaluation", ev)
    for s in (S.PENDING_UNDERWRITING, S.PENDING_HUMAN_REVIEW):
        env.lifecycle.transition(env.aid, s, SYSTEM)
    fp = material_fingerprint(c.applicant, c.application, c.credit_report, c.income_assessment)
    rec = r.recommendations.add(
        UnderwritingRecommendation(
            recommendation_id=uuid4(),
            application_id=env.aid,
            outcome=outcome,
            debt_burden_ratio=Decimal("0.3"),
            rationale=["r"],
            policy_version=policy.policy_version,
            created_at=now_dubai(),
            application_fingerprint=fp,
        )
    )
    return rec, fp


def decide(env, rec, fp, outcome=DecisionOutcome.APPROVED, principal=None, **kw):
    args = dict(
        principal=principal or env.officer,
        application_id=env.aid,
        recommendation_id=rec.recommendation_id,
        recommendation_version=rec.version,
        application_fingerprint=fp,
        outcome=outcome,
        reason="Reviewed evidence",
    )
    args.update(kw)
    return env.approval.decide(**args)


# ---------- lifecycle service ----------
def test_submit_moves_draft_to_submitted_and_audits(env):
    app, v = env.repos.applications.get(env.aid)
    assert app.status is S.SUBMITTED and v >= 2
    types = [e.event_type for e in env.repos.audit.list(env.aid)]
    assert types == [AuditEventType.APPLICATION_SUBMITTED, AuditEventType.STATE_TRANSITION]


def test_submit_duplicate_is_rejected_atomically(env):
    from loanflow.persistence.errors import DuplicateRecordError

    before = env.repos.audit.head()
    with pytest.raises(DuplicateRecordError):
        env.cases.submit(CaseFile(env.case.applicant, env.case.application))
    assert env.repos.audit.head() == before  # nothing partially written


def test_invalid_transition_rejected_and_audited(env):
    with pytest.raises(InvalidTransitionError):
        env.lifecycle.transition(env.aid, S.APPROVED, SYSTEM)
    assert env.repos.applications.get(env.aid)[0].status is S.SUBMITTED
    assert env.repos.audit.list(env.aid)[-1].event_type is AuditEventType.ACCESS_DENIED


def test_unauthorized_actor_rejected(env):
    with pytest.raises(UnauthorizedTransitionError):
        env.lifecycle.transition(env.aid, S.VALIDATING, env.officer)  # humans don't run validation


def test_stale_expected_version_rejected(env):
    from loanflow.persistence.errors import ConcurrencyError

    _, v = env.repos.applications.get(env.aid)
    env.lifecycle.transition(env.aid, S.VALIDATING, SYSTEM)
    with pytest.raises(ConcurrencyError):
        env.lifecycle.transition(env.aid, S.ASSESSMENT_IN_PROGRESS, SYSTEM, expected_version=v)


def test_forged_human_principal_cannot_transition(env):
    forged = Principal(ActorType.HUMAN, "rev-1", "Layla Reviewer", "loan_officer", token="deadbeef")
    with pytest.raises(AccessDeniedError):
        env.lifecycle.transition(env.aid, S.VALIDATING, forged)
    assert env.repos.audit.list(env.aid)[-1].event_type is AuditEventType.ACCESS_DENIED
    assert "deadbeef" not in env.repos.audit.list(env.aid)[-1].model_dump_json()


def test_decision_transitions_refused_outside_approval_service(env, products, policy):
    to_review(env, products, policy)
    for target in (S.APPROVED, S.REJECTED, S.RETURNED_FOR_INFORMATION):
        with pytest.raises(DecisionRequiresApprovalServiceError):
            env.lifecycle.transition(env.aid, target, env.officer)
    assert env.repos.applications.get(env.aid)[0].status is S.PENDING_HUMAN_REVIEW


def test_apply_decision_is_not_a_backdoor_for_agents_or_other_states(env, products, policy):
    to_review(env, products, policy)
    _, v = env.repos.applications.get(env.aid)
    with pytest.raises(UnauthorizedTransitionError):
        env.lifecycle.apply_decision(
            env.aid, S.APPROVED, agent_principal(AgentName.UNDERWRITING), v, {}
        )
    with pytest.raises(InvalidTransitionError):
        env.lifecycle.apply_decision(env.aid, S.PENDING_UNDERWRITING, env.officer, v, {})
    with pytest.raises(DecisionRequiresApprovalServiceError):  # a non-decision edge
        env.lifecycle.apply_decision(env.aid, S.VALIDATING, SYSTEM, v, {})


# ---------- identity ----------
def test_authentication_failures(env):
    for rid, cred in [("rev-1", "wrong-password"), ("nobody", "correct-horse-battery")]:
        with pytest.raises(AccessDeniedError):
            env.identity.authenticate(rid, cred)


def test_register_reviewer_validation():
    ids = IdentityService()
    with pytest.raises(ValueError):
        ids.register_reviewer("x", "X", "superuser", "longenough1")
    with pytest.raises(ValueError):
        ids.register_reviewer("x", "X", "loan_officer", "short")


def test_token_bound_to_this_service_instance(env):
    other = IdentityService(secret=b"another-secret-entirely-different")
    assert not other.verify(env.officer)
    assert env.identity.verify(env.officer) and env.identity.verify(SYSTEM)


def test_token_not_in_repr(env):
    assert env.officer.token and env.officer.token not in repr(env.officer)


# ---------- approval boundary ----------
def test_authorized_human_approval_end_to_end(env, products, policy):
    rec, fp = to_review(env, products, policy)
    d = decide(env, rec, fp)
    assert d.outcome is DecisionOutcome.APPROVED and d.decided_by == "Layla Reviewer"
    assert d.recommendation_version == rec.version and d.application_fingerprint == fp
    assert env.repos.applications.get(env.aid)[0].status is S.APPROVED
    assert env.repos.approvals.for_application(env.aid) == [d]
    last = env.repos.audit.list(env.aid)
    assert last[-2].event_type is AuditEventType.HUMAN_DECISION_RECORDED
    assert last[-2].actor_type is ActorType.HUMAN and last[-2].actor_id == "rev-1"
    assert verify_chain(env.repos.db).ok


@pytest.mark.parametrize(
    "outcome,state",
    [
        (DecisionOutcome.DECLINED, S.REJECTED),
        (DecisionOutcome.RETURNED_FOR_INFO, S.RETURNED_FOR_INFORMATION),
    ],
)
def test_other_human_outcomes(env, products, policy, outcome, state):
    rec, fp = to_review(env, products, policy)
    decide(env, rec, fp, outcome)
    assert env.repos.applications.get(env.aid)[0].status is state


def test_agent_cannot_approve(env, products, policy):
    rec, fp = to_review(env, products, policy)
    for agent in AgentName:
        with pytest.raises(AccessDeniedError):
            decide(env, rec, fp, principal=agent_principal(agent))
    with pytest.raises(AccessDeniedError):
        decide(env, rec, fp, principal=SYSTEM)
    assert env.repos.applications.get(env.aid)[0].status is S.PENDING_HUMAN_REVIEW
    assert env.repos.approvals.for_application(env.aid) == []


def test_agent_impersonating_human_with_forged_identity_fails(env, products, policy):
    rec, fp = to_review(env, products, policy)
    forged = [
        Principal(ActorType.HUMAN, "rev-1", "Layla Reviewer", "loan_officer"),  # no token
        Principal(ActorType.HUMAN, "rev-1", "Layla Reviewer", "loan_officer", token="0" * 64),
        Principal(ActorType.HUMAN, "underwriting", "Underwriting", "loan_officer", token="x"),
        # real token for a different role/id, replayed with an elevated role
        Principal(
            ActorType.HUMAN,
            "aud-1",
            "Omar Auditor",
            "loan_officer",
            token=env.identity.authenticate("aud-1", "auditor-credential-1").token,
        ),
    ]
    for p in forged:
        with pytest.raises(AccessDeniedError):
            decide(env, rec, fp, principal=p)
    assert env.repos.applications.get(env.aid)[0].status is S.PENDING_HUMAN_REVIEW
    denials = [
        e for e in env.repos.audit.list(env.aid) if e.event_type is AuditEventType.ACCESS_DENIED
    ]
    assert len(denials) == len(forged)


def test_authenticated_but_unauthorized_role_cannot_decide(env, products, policy):
    rec, fp = to_review(env, products, policy)
    auditor = env.identity.authenticate("aud-1", "auditor-credential-1")
    with pytest.raises(AccessDeniedError):
        decide(env, rec, fp, principal=auditor)


def test_decision_requires_review_state_and_reason(env, products, policy):
    rec, fp = to_review(env, products, policy)
    with pytest.raises(ApprovalError):
        decide(env, rec, fp, reason="   ")
    decide(env, rec, fp)
    with pytest.raises(ApprovalError):  # already decided: not pending review
        decide(env, rec, fp)


def test_cannot_approve_before_review(env):
    rec = env.repos.recommendations.add(
        UnderwritingRecommendation(
            recommendation_id=uuid4(),
            application_id=env.aid,
            outcome=RecommendationOutcome.RECOMMEND_APPROVE,
            debt_burden_ratio=Decimal("0.1"),
            rationale=["r"],
            policy_version="v",
            created_at=now_dubai(),
        )
    )
    with pytest.raises(ApprovalError):
        decide(env, rec, "x")


def test_wrong_recommendation_version_or_id_is_stale(env, products, policy):
    rec, fp = to_review(env, products, policy)
    with pytest.raises(StaleApprovalError):
        decide(env, rec, fp, recommendation_version=rec.version + 1)
    with pytest.raises(StaleApprovalError):
        decide(env, rec, fp, recommendation_id=uuid4())


def test_superseded_recommendation_cannot_be_approved(env, products, policy):
    rec1, fp = to_review(env, products, policy)
    rec2 = env.repos.recommendations.add(rec1.model_copy(update={"recommendation_id": uuid4()}))
    assert rec2.version == 2
    with pytest.raises(StaleApprovalError):
        decide(env, rec1, fp)
    decide(env, rec2, fp)


def test_wrong_fingerprint_reviewed_is_stale(env, products, policy):
    rec, _ = to_review(env, products, policy)
    with pytest.raises(StaleApprovalError):
        decide(env, rec, "0" * 64)


def test_material_change_behind_the_back_invalidates_approval(env, products, policy):
    rec, fp = to_review(env, products, policy)
    app, v = env.repos.applications.get(env.aid)
    env.repos.applications.update_material(
        app.model_copy(update={"requested_amount": Decimal("250000")}), v
    )
    with pytest.raises(StaleApprovalError):
        decide(env, rec, fp)
    assert env.repos.applications.get(env.aid)[0].status is S.PENDING_HUMAN_REVIEW


def test_credit_data_change_invalidates_approval(env, products, policy):
    rec, fp = to_review(env, products, policy)
    env.repos.case_data.put_credit_report(
        env.case.credit_report.model_copy(update={"credit_score": 650})
    )
    with pytest.raises(StaleApprovalError):
        decide(env, rec, fp)


def test_amend_reopens_validation_and_clears_checkpoint(env, products, policy):
    rec, fp = to_review(env, products, policy)
    env.cases.checkpoints.reset(env.aid, "corr-1")
    env.cases.amend(env.aid, tenor_months=36)
    assert env.repos.applications.get(env.aid)[0].status is S.VALIDATING
    assert env.repos.applications.get(env.aid)[0].tenor_months == 36
    assert env.cases.checkpoints.load(env.aid)[0].completed == []
    with pytest.raises(ApprovalError):  # no longer pending review
        decide(env, rec, fp)
    types = [e.event_type for e in env.repos.audit.list(env.aid)]
    assert AuditEventType.MATERIAL_CHANGE in types


def test_amend_returned_case_resubmits_and_decided_case_is_frozen(env, products, policy):
    env.lifecycle.transition(env.aid, S.VALIDATING, SYSTEM)
    env.lifecycle.transition(env.aid, S.RETURNED_FOR_INFORMATION, SYSTEM)
    env.cases.amend(
        env.aid, credit_report=env.case.credit_report, income_assessment=env.case.income_assessment
    )
    assert env.repos.applications.get(env.aid)[0].status is S.SUBMITTED


def test_decided_application_cannot_be_amended(env, products, policy):
    rec, fp = to_review(env, products, policy)
    decide(env, rec, fp)
    with pytest.raises(ApprovalError):
        env.cases.amend(env.aid, requested_amount=Decimal("1000"))


def test_amend_in_early_state_just_updates(env):
    env.cases.amend(env.aid, requested_amount=Decimal("90000.00"))
    app, _ = env.repos.applications.get(env.aid)
    assert app.requested_amount == Decimal("90000.00") and app.status is S.SUBMITTED


def test_policy_ineligible_cannot_be_approved(env, products, policy):
    rec, fp = to_review(env, products, policy)
    bad = env.repos.case_data.get_assessment(
        env.aid,
        "policy_evaluation",
        type(
            evaluate_policy(
                applicant=env.case.applicant,
                application=env.case.application,
                product=products["PL-STD"],
                credit=env.case.credit_report,
                income=env.case.income_assessment,
                policy=policy,
                as_of=AS_OF,
            )
        ),
    )
    failing = bad.model_copy(
        update={"findings": [bad.findings[0].model_copy(update={"passed": False})]}
    )
    env.repos.case_data.put_assessment(env.aid, "policy_evaluation", failing)
    with pytest.raises(ApprovalError):
        decide(env, rec, fp)


def test_policy_evaluation_missing_blocks_approval(env, products, policy):
    rec, fp = to_review(env, products, policy)
    env.repos.db.conn.execute("DELETE FROM assessments WHERE kind = 'policy_evaluation'")
    with pytest.raises(ApprovalError):
        decide(env, rec, fp)


def test_override_of_non_approve_recommendation_is_flagged_in_audit(env, products, policy):
    rec, fp = to_review(env, products, policy, RecommendationOutcome.REFER_TO_HUMAN)
    decide(env, rec, fp)
    ev = next(
        e
        for e in env.repos.audit.list(env.aid)
        if e.event_type is AuditEventType.HUMAN_DECISION_RECORDED
    )
    assert ev.details["override_of_recommendation"] is True


def test_concurrent_double_decision_second_loses(env, products, policy):
    rec, fp = to_review(env, products, policy)
    decide(env, rec, fp, DecisionOutcome.DECLINED)
    with pytest.raises(ApprovalError):
        decide(env, rec, fp, DecisionOutcome.APPROVED)
    assert env.repos.applications.get(env.aid)[0].status is S.REJECTED


def test_failed_decision_rolls_back_everything(env, products, policy, monkeypatch):
    rec, fp = to_review(env, products, policy)

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(env.lifecycle, "apply_decision", boom)
    with pytest.raises(RuntimeError):
        decide(env, rec, fp)
    assert env.repos.approvals.for_application(env.aid) == []
    assert env.repos.applications.get(env.aid)[0].status is S.PENDING_HUMAN_REVIEW
    assert not any(
        e.event_type is AuditEventType.HUMAN_DECISION_RECORDED
        for e in env.repos.audit.list(env.aid)
    )
