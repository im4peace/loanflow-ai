"""Pure application lifecycle: states, legal transitions and who may perform them."""

from dataclasses import dataclass

from loanflow.domain.enums import ActorType, ApplicationStatus
from loanflow.domain.errors import LoanFlowError

S = ApplicationStatus
H, A, SYS = ActorType.HUMAN, ActorType.AGENT, ActorType.SYSTEM


class InvalidTransitionError(LoanFlowError):
    """The requested state change is not in the transition table."""


class UnauthorizedTransitionError(LoanFlowError):
    """The actor type is not permitted to perform this transition."""


@dataclass(frozen=True)
class Rule:
    actors: frozenset[ActorType]
    decision: bool = False  # human decision: only via the approval service


def _r(*actors: ActorType, decision: bool = False) -> Rule:
    return Rule(frozenset(actors), decision)


TRANSITIONS: dict[tuple[S, S], Rule] = {
    (S.DRAFT, S.SUBMITTED): _r(SYS, H),
    (S.SUBMITTED, S.VALIDATING): _r(SYS, A),
    (S.VALIDATING, S.ASSESSMENT_IN_PROGRESS): _r(SYS, A),
    (S.VALIDATING, S.RETURNED_FOR_INFORMATION): _r(SYS, A),
    (S.VALIDATING, S.FAILED): _r(SYS, A),
    (S.ASSESSMENT_IN_PROGRESS, S.POLICY_INELIGIBLE): _r(SYS),
    (S.ASSESSMENT_IN_PROGRESS, S.PENDING_UNDERWRITING): _r(SYS),
    (S.ASSESSMENT_IN_PROGRESS, S.RETURNED_FOR_INFORMATION): _r(SYS, A),
    (S.ASSESSMENT_IN_PROGRESS, S.FAILED): _r(SYS, A),
    (S.PENDING_UNDERWRITING, S.PENDING_HUMAN_REVIEW): _r(SYS, A),
    (S.PENDING_UNDERWRITING, S.FAILED): _r(SYS, A),
    # Binding decisions: human only, and only through the approval service.
    (S.PENDING_HUMAN_REVIEW, S.APPROVED): _r(H, decision=True),
    (S.PENDING_HUMAN_REVIEW, S.REJECTED): _r(H, decision=True),
    (S.PENDING_HUMAN_REVIEW, S.RETURNED_FOR_INFORMATION): _r(H, decision=True),
    # A material change reopens validation; any earlier recommendation becomes stale.
    (S.PENDING_HUMAN_REVIEW, S.VALIDATING): _r(SYS),
    (S.PENDING_UNDERWRITING, S.VALIDATING): _r(SYS),
    (S.ASSESSMENT_IN_PROGRESS, S.VALIDATING): _r(SYS),
    # Ineligible cases can only be closed by a human; there is no path to APPROVED.
    (S.POLICY_INELIGIBLE, S.REJECTED): _r(H),
    (S.POLICY_INELIGIBLE, S.RETURNED_FOR_INFORMATION): _r(H),
    (S.RETURNED_FOR_INFORMATION, S.SUBMITTED): _r(SYS, H),
    (S.FAILED, S.SUBMITTED): _r(SYS),
}

TERMINAL = frozenset({S.APPROVED, S.REJECTED})


def rule_for(src: S, dst: S) -> Rule:
    try:
        return TRANSITIONS[(S(src), S(dst))]
    except KeyError:
        raise InvalidTransitionError(f"transition {src} -> {dst} is not allowed") from None


def check_transition(src: S, dst: S, actor: ActorType) -> Rule:
    rule = rule_for(src, dst)
    if actor not in rule.actors:
        raise UnauthorizedTransitionError(f"{actor} may not perform {src} -> {dst}")
    return rule


def allowed_from(src: S) -> list[S]:
    return sorted((d for (s, d) in TRANSITIONS if s == src), key=lambda x: x.value)
