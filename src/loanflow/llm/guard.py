"""Runtime guard: a narrative that is not grounded in the trusted facts never reaches a user.

The narrative is advisory text only (constraint 14). If any claim is unsupported the caller falls
back to the deterministic summary, so a misbehaving or manipulated model cannot put invented
numbers, decision language or fabricated evidence in front of a reviewer. This is a lexical
control, not a proof of truthfulness.
"""

from collections.abc import Mapping

from loanflow.llm.grounding import GroundingResult, check


def narrative_is_grounded(summary: str, facts: Mapping[str, object]) -> GroundingResult:
    return check(summary, facts)
