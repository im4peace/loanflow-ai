"""Credit Assessment Agent: deterministic risk indicators from the (synthetic) bureau report,
plus an optional LLM narrative of those facts. Missing data is reported, never invented."""

from loanflow.agents._narrative import narrate
from loanflow.agents.base import AgentOutcome, BaseAgent
from loanflow.agents.schemas import CreditAssessmentResult, CreditInput, RiskIndicator
from loanflow.domain.enums import AgentName
from loanflow.llm.structured import StructuredLLMClient

# Illustrative bands for the simulated 300-900 scale. Not a real scoring methodology.
LOW_SCORE_FROM, MEDIUM_SCORE_FROM = 700, 600


class CreditAssessmentAgent(BaseAgent[CreditInput, CreditAssessmentResult]):
    name = AgentName.CREDIT_ASSESSMENT
    output_model = CreditAssessmentResult

    def __init__(self, llm: StructuredLLMClient | None = None) -> None:
        self.llm = llm

    def summarize_input(self, application_id, inp):
        return f"application={application_id} report_present={inp.credit_report is not None}"

    def summarize_output(self, out):
        return (
            f"band={out.risk_band} indicators={len(out.risk_indicators)} src={out.narrative_source}"
        )

    def evidence_refs(self, application_id, inp):
        refs = [f"application:{application_id}", *inp.provenance]
        return refs + ([f"credit_report:{inp.applicant_id}"] if inp.credit_report else [])

    def execute(self, inp: CreditInput) -> AgentOutcome[CreditAssessmentResult]:
        r = inp.credit_report
        if inp.bureau_issues:  # an internally inconsistent report is not evidence
            out = CreditAssessmentResult(
                data_available=False, credit_score=None, risk_band="unknown", risk_indicators=[],
                missing=[f"bureau_data_inconsistent:{c}" for c in inp.bureau_issues],
                summary="The simulated bureau report is internally inconsistent; it was not used.",
                narrative_source="deterministic",
            )  # fmt: skip
            return AgentOutcome(out)
        if r is None:
            out = CreditAssessmentResult(
                data_available=False, credit_score=None, risk_band="unknown", risk_indicators=[],
                missing=["credit_report"],
                summary="No credit report is available; no credit conclusions were drawn.",
                narrative_source="deterministic",
            )  # fmt: skip
            return AgentOutcome(out)

        ind: list[RiskIndicator] = []
        if r.credit_score >= LOW_SCORE_FROM:
            band, sev = "low", "low"
        elif r.credit_score >= MEDIUM_SCORE_FROM:
            band, sev = "medium", "medium"
        else:
            band, sev = "high", "high"
        ind.append(RiskIndicator(code="SCORE_BAND", severity=sev, detail=f"score {r.credit_score}"))
        if r.missed_payments_12m:
            s = "high" if r.missed_payments_12m >= 3 else "medium"
            ind.append(RiskIndicator(code="MISSED_PAYMENTS", severity=s,
                                     detail=f"{r.missed_payments_12m} missed in 12m"))  # fmt: skip
        if r.active_facilities >= 5:
            ind.append(RiskIndicator(code="MANY_FACILITIES", severity="medium",
                                     detail=f"{r.active_facilities} facilities"))  # fmt: skip
        order = {"low": 0, "medium": 1, "high": 2}
        overall = max((i.severity for i in ind), key=order.__getitem__)
        facts = {
            "credit_score": r.credit_score,
            "score_band": band,
            "missed_payments_12m": r.missed_payments_12m,
            "active_facilities": r.active_facilities,
            "overall_risk": overall,
        }
        det = (
            f"Simulated bureau score {r.credit_score} ({band} band); "
            f"{r.missed_payments_12m} missed payment(s) in 12 months; "
            f"{r.active_facilities} active facilities."
        )
        narrative, model, provider, usage = narrate(self.llm, facts)
        source = "llm" if narrative else ("deterministic_fallback" if self.llm else "deterministic")
        out = CreditAssessmentResult(
            data_available=True, credit_score=r.credit_score, risk_band=overall,
            risk_indicators=ind, missing=[],
            summary=narrative.summary if narrative else det,
            narrative_source=source,
        )  # fmt: skip
        return AgentOutcome(out, model_id=model, provider=provider, usage=usage)
