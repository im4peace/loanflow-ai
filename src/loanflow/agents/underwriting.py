"""Underwriting Agent: turns deterministic findings into an ADVISORY recommendation.

The outcome is a pure function of policy findings, credit risk and affordability. The LLM may only
add a clearly labelled narrative line; it cannot change the outcome. The output always requires a
human decision.
"""

from decimal import Decimal

from loanflow.agents._narrative import narrate
from loanflow.agents.base import AgentOutcome, BaseAgent
from loanflow.agents.schemas import UnderwritingInput, UnderwritingOutput
from loanflow.domain.enums import AgentName, RecommendationOutcome
from loanflow.llm.structured import StructuredLLMClient

AI_PREFIX = "AI-generated narrative (unverified, non-binding): "


class UnderwritingAgent(BaseAgent[UnderwritingInput, UnderwritingOutput]):
    name = AgentName.UNDERWRITING
    output_model = UnderwritingOutput

    def __init__(self, llm: StructuredLLMClient | None = None) -> None:
        self.llm = llm

    def summarize_output(self, out):
        return f"outcome={out.outcome.value} rationale_lines={len(out.rationale)}"

    def evidence_refs(self, application_id, inp):
        return [
            f"application:{application_id}",
            f"policy:{inp.policy.policy_version}",
            f"fingerprint:{inp.fingerprint[:16]}",
        ]

    def execute(self, inp: UnderwritingInput) -> AgentOutcome[UnderwritingOutput]:
        pol, credit, aff = inp.policy, inp.credit, inp.affordability
        rationale: list[str] = []
        for f in pol.findings:
            tag = "PASS" if f.passed else ("FAIL" if f.severity.value == "hard" else "REFER")
            rationale.append(
                f"[{tag}] {f.rule_id}: {f.message} (actual {f.actual}, limit {f.limit})"
            )
        rationale.append(f"Credit risk band: {credit.risk_band}. {credit.summary}")
        if aff.computable:
            rationale.append(
                f"Debt burden ratio {aff.debt_burden_ratio:.4f} vs cap {aff.max_dbr}; "
                f"monthly repayment AED {aff.monthly_repayment}."
            )
        else:
            rationale.append(f"Affordability not computable: {aff.reason}.")

        if pol.hard_failures:
            outcome = RecommendationOutcome.RECOMMEND_DECLINE
        elif (
            pol.referrals
            or credit.risk_band in {"high", "unknown"}
            or not aff.computable
            or not aff.is_affordable
        ):
            outcome = RecommendationOutcome.REFER_TO_HUMAN
        else:
            outcome = RecommendationOutcome.RECOMMEND_APPROVE
        rationale.append(f"Advisory outcome: {outcome.value}. A human decision is required.")

        facts = {
            "advisory_outcome": outcome.value,
            "failed_rules": len([f for f in pol.findings if not f.passed]),
            "credit_risk_band": credit.risk_band,
        }
        narrative, model, provider, usage = narrate(self.llm, facts)
        if narrative:
            rationale.append(AI_PREFIX + narrative.summary)
        dbr = aff.debt_burden_ratio if aff.debt_burden_ratio is not None else Decimal("0")
        out = UnderwritingOutput(
            outcome=outcome,
            rationale=rationale,
            evidence_refs=self.evidence_refs(inp.application_id, inp),
            debt_burden_ratio=dbr,
            narrative_source="llm" if narrative else "deterministic_fallback",
        )
        return AgentOutcome(out, model_id=model, provider=provider, usage=usage)
