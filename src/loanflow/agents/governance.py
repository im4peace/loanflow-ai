"""Audit and Governance Agent: checks evidence and workflow invariants on a state snapshot."""

from loanflow.agents.base import AgentOutcome, BaseAgent
from loanflow.agents.schemas import GovernanceFinding, GovernanceInput, GovernanceReport
from loanflow.domain.enums import AgentName, ApplicationStatus

S = ApplicationStatus
STEP_AGENT = {
    "onboarding": "customer_onboarding",
    "credit": "credit_assessment",
    "affordability": "income_affordability",
    "underwriting": "underwriting",
}
NEEDS_POLICY = {S.PENDING_UNDERWRITING, S.PENDING_HUMAN_REVIEW, S.APPROVED, S.REJECTED}
NEEDS_RECOMMENDATION = {S.PENDING_HUMAN_REVIEW, S.APPROVED, S.REJECTED}


class GovernanceAgent(BaseAgent[GovernanceInput, GovernanceReport]):
    name = AgentName.AUDIT_GOVERNANCE
    output_model = GovernanceReport
    max_retries = 0

    def summarize_output(self, out):
        return f"ok={out.ok} findings={len(out.findings)}"

    def execute(self, inp: GovernanceInput) -> AgentOutcome[GovernanceReport]:
        f: list[GovernanceFinding] = []

        def add(sev, code, detail):
            f.append(GovernanceFinding(severity=sev, code=code, detail=detail))

        ok_agents = {e.agent for e in inp.executions if e.status == "succeeded"}
        for step in inp.completed_steps:
            agent = STEP_AGENT.get(step)
            if agent and agent not in ok_agents:
                add(
                    "critical",
                    "MISSING_EXECUTION_EVIDENCE",
                    f"step {step} lacks a successful execution",
                )
        if inp.status in NEEDS_POLICY and not inp.has_policy_evaluation:
            add("critical", "MISSING_POLICY_EVALUATION", "no policy evaluation on record")
        if inp.status in NEEDS_RECOMMENDATION and not inp.has_recommendation:
            add("critical", "MISSING_RECOMMENDATION", "no underwriting recommendation on record")
        if inp.status is S.PENDING_HUMAN_REVIEW and inp.policy_eligible is False:
            add("critical", "INVALID_STATE_POLICY_BYPASS", "policy-ineligible case in human review")
        if inp.status is S.POLICY_INELIGIBLE and inp.policy_eligible is True:
            add("critical", "INVALID_STATE_INELIGIBLE", "state says ineligible but policy passed")
        if inp.status in {S.APPROVED, S.REJECTED} and inp.decision_count != 1:
            add("critical", "DECISION_RECORD_MISMATCH", f"{inp.decision_count} decision records")
        if inp.status is S.PENDING_HUMAN_REVIEW and inp.decision_count > 0:
            add("critical", "DECISION_WITHOUT_STATE_CHANGE", "decision recorded but still pending")
        if inp.recommendation_current is False and inp.status is S.PENDING_HUMAN_REVIEW:
            add("warning", "STALE_RECOMMENDATION", "recommendation no longer matches case data")
        if not inp.audit_chain_ok:
            add("critical", "AUDIT_CHAIN_INVALID", "audit hash chain failed verification")
        retried = [e.agent for e in inp.executions if e.retry_count > 0]
        if retried:
            add("info", "RETRIES_OCCURRED", f"retries for: {', '.join(sorted(set(retried)))}")
        return AgentOutcome(
            GovernanceReport(ok=not any(x.severity == "critical" for x in f), findings=f)
        )
