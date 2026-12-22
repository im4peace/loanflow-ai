"""KYC & Compliance Agent: deterministic routing of simulated identity and screening outcomes.

It never treats an unresolved check as success: the only path to ``verified`` is an identity result
of "verified" AND a screening result of "clear". It cannot approve anything.
"""

from loanflow.agents.base import AgentOutcome, BaseAgent
from loanflow.agents.schemas import KYCComplianceResult, KYCInput
from loanflow.domain.enums import AgentName

_ID_REASONS = {
    "mismatch": "IDENTITY_MISMATCH",
    "expired": "IDENTITY_EXPIRED",
    "missing_information": "IDENTITY_INFORMATION_MISSING",
}


class KYCComplianceAgent(BaseAgent[KYCInput, KYCComplianceResult]):
    name = AgentName.KYC_COMPLIANCE
    output_model = KYCComplianceResult
    max_retries = 0

    def summarize_input(self, application_id, inp):
        return f"application={application_id} identity={inp.identity_status or inp.identity_error}"

    def summarize_output(self, out):
        return f"kyc={out.kyc_status} compliance={out.compliance_status} route={out.route}"

    def evidence_refs(self, application_id, inp):
        return [f"application:{application_id}", *inp.provenance]

    def execute(self, inp: KYCInput) -> AgentOutcome[KYCComplianceResult]:
        reasons: list[str] = []
        # identity
        if inp.identity_status == "verified":
            kyc = "verified"
        elif inp.identity_status in _ID_REASONS:
            kyc = "needs_information" if inp.identity_status == "missing_information" else "failed"
            reasons.append(_ID_REASONS[inp.identity_status])
        else:
            kyc = "unresolved"
            reasons.append(f"IDENTITY_UNRESOLVED:{inp.identity_error or 'no_response'}")
        # screening
        if inp.screening_status == "clear":
            comp = "clear"
        elif inp.screening_status == "confirmed_block":
            comp = "blocked"
            reasons.append("SCREENING_CONFIRMED_BLOCK")
        elif inp.screening_status in {"potential_match", "insufficient_information"}:
            comp = "needs_human_review"
            reasons.append(f"SCREENING_{inp.screening_status.upper()}")
        else:
            comp = "unresolved"
            reasons.append(f"SCREENING_UNRESOLVED:{inp.screening_error or 'no_response'}")

        if comp == "blocked":
            route = "block"
        elif kyc in {"failed", "needs_information"} or comp == "needs_human_review":
            route = "manual"
        elif kyc == "unresolved" or comp == "unresolved":
            route = "retry"
        else:
            route = "continue"
        out = KYCComplianceResult(
            kyc_status=kyc, compliance_status=comp, route=route, reasons=reasons,
            verified=kyc == "verified" and comp == "clear",
            requires_human_review=route in {"manual", "block"},
        )  # fmt: skip
        return AgentOutcome(out)
