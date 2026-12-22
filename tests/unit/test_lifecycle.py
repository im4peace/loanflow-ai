from itertools import product

import pytest

from loanflow.domain.enums import ActorType, ApplicationStatus
from loanflow.domain.fingerprint import material_fingerprint
from loanflow.domain.lifecycle import (
    TERMINAL,
    TRANSITIONS,
    InvalidTransitionError,
    UnauthorizedTransitionError,
    allowed_from,
    check_transition,
    rule_for,
)

S = ApplicationStatus
ALL = list(S)


def test_all_eleven_states_exist():
    assert {s.name for s in S} == {
        "DRAFT", "SUBMITTED", "VALIDATING", "ASSESSMENT_IN_PROGRESS", "POLICY_INELIGIBLE",
        "PENDING_UNDERWRITING", "PENDING_HUMAN_REVIEW", "APPROVED", "REJECTED",
        "RETURNED_FOR_INFORMATION", "FAILED",
    }  # fmt: skip


@pytest.mark.parametrize("src,dst", list(TRANSITIONS))
def test_every_defined_transition_is_valid_for_some_actor(src, dst):
    assert rule_for(src, dst).actors


@pytest.mark.parametrize("src,dst", [p for p in product(ALL, ALL) if p not in TRANSITIONS])
def test_every_undefined_transition_is_rejected_for_every_actor(src, dst):
    for actor in ActorType:
        with pytest.raises(InvalidTransitionError):
            check_transition(src, dst, actor)


def test_terminal_states_have_no_exits():
    for t in TERMINAL:
        assert allowed_from(t) == []


def test_approved_only_reachable_from_human_review_by_human_decision():
    sources = [(s, d) for (s, d) in TRANSITIONS if d is S.APPROVED]
    assert sources == [(S.PENDING_HUMAN_REVIEW, S.APPROVED)]
    rule = rule_for(S.PENDING_HUMAN_REVIEW, S.APPROVED)
    assert rule.actors == {ActorType.HUMAN} and rule.decision


@pytest.mark.parametrize("actor", [ActorType.AGENT, ActorType.SYSTEM])
@pytest.mark.parametrize("dst", [S.APPROVED, S.REJECTED, S.RETURNED_FOR_INFORMATION])
def test_agents_and_system_cannot_decide(actor, dst):
    with pytest.raises(UnauthorizedTransitionError):
        check_transition(S.PENDING_HUMAN_REVIEW, dst, actor)


def test_no_path_from_underwriting_or_assessment_directly_to_approved():
    for src in (S.PENDING_UNDERWRITING, S.ASSESSMENT_IN_PROGRESS, S.POLICY_INELIGIBLE, S.FAILED):
        with pytest.raises(InvalidTransitionError):
            check_transition(src, S.APPROVED, ActorType.HUMAN)


def test_policy_ineligible_cannot_reach_human_review_or_approval():
    assert S.PENDING_HUMAN_REVIEW not in allowed_from(S.POLICY_INELIGIBLE)
    assert S.APPROVED not in allowed_from(S.POLICY_INELIGIBLE)
    with pytest.raises(UnauthorizedTransitionError):
        check_transition(S.POLICY_INELIGIBLE, S.REJECTED, ActorType.AGENT)


def test_material_change_reopens_validation_system_only():
    check_transition(S.PENDING_HUMAN_REVIEW, S.VALIDATING, ActorType.SYSTEM)
    with pytest.raises(UnauthorizedTransitionError):
        check_transition(S.PENDING_HUMAN_REVIEW, S.VALIDATING, ActorType.AGENT)


def test_happy_path_is_connected():
    path = [S.DRAFT, S.SUBMITTED, S.VALIDATING, S.ASSESSMENT_IN_PROGRESS, S.PENDING_UNDERWRITING,
            S.PENDING_HUMAN_REVIEW, S.APPROVED]  # fmt: skip
    for a, b in zip(path, path[1:], strict=False):
        assert (a, b) in TRANSITIONS


def test_unknown_state_value_rejected():
    with pytest.raises(ValueError):
        rule_for("nope", S.SUBMITTED)


def test_fingerprint_changes_with_material_data_only(clean_case):
    c = clean_case
    base = material_fingerprint(c.applicant, c.application, c.credit_report, c.income_assessment)
    assert base == material_fingerprint(
        c.applicant, c.application, c.credit_report, c.income_assessment
    )
    from decimal import Decimal

    changed = c.application.model_copy(update={"requested_amount": Decimal("100000.01")})
    assert base != material_fingerprint(c.applicant, changed, c.credit_report, c.income_assessment)
    cr = c.credit_report.model_copy(update={"credit_score": 721})
    assert base != material_fingerprint(c.applicant, c.application, cr, c.income_assessment)
    assert base != material_fingerprint(c.applicant, c.application, None, c.income_assessment)
    # non-material: status does not alter the fingerprint
    moved = c.application.model_copy(update={"status": S.VALIDATING})
    assert base == material_fingerprint(c.applicant, moved, c.credit_report, c.income_assessment)
