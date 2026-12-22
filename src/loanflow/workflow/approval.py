"""The trusted approval boundary: the only code path that can APPROVE, REJECT or RETURN a case
from human review. It requires an authentic human principal and binds the decision to the exact
recommendation version and material-data fingerprint that the reviewer saw."""

from collections.abc import Callable
from datetime import datetime
from typing import NoReturn
from uuid import UUID, uuid4

from loanflow.domain.enums import (
    ApplicationStatus,
    AuditEventType,
    DecisionOutcome,
    RecommendationOutcome,
)
from loanflow.domain.fingerprint import material_fingerprint
from loanflow.domain.models import ApprovalDecision
from loanflow.persistence.container import Repositories
from loanflow.policy.engine import PolicyEvaluation
from loanflow.timeutil import now_dubai
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.errors import AccessDeniedError, ApprovalError, StaleApprovalError
from loanflow.workflow.identity import (
    APPROVER_ROLES,
    DECIDER_ROLES,
    IdentityService,
    Principal,
)
from loanflow.workflow.lifecycle_service import LifecycleService

S = ApplicationStatus
_TARGET = {
    DecisionOutcome.APPROVED: S.APPROVED,
    DecisionOutcome.DECLINED: S.REJECTED,
    DecisionOutcome.RETURNED_FOR_INFO: S.RETURNED_FOR_INFORMATION,
}


def current_fingerprint(repos: Repositories, application_id: UUID) -> str:
    app, _ = repos.applications.get(application_id)
    applicant = repos.applicants.get(app.applicant_id)
    return material_fingerprint(
        applicant,
        app,
        repos.case_data.get_credit_report(app.applicant_id),
        repos.case_data.get_income_assessment(app.applicant_id),
    )


class ApprovalService:
    def __init__(
        self,
        repos: Repositories,
        identity: IdentityService,
        lifecycle: LifecycleService,
        audit: AuditLogger,
        clock: Callable[[], datetime] = now_dubai,
    ) -> None:
        self.repos, self.identity, self.lifecycle, self.audit, self.clock = (
            repos, identity, lifecycle, audit, clock,
        )  # fmt: skip

    def _refuse(self, principal: Principal, application_id: UUID, exc: Exception) -> NoReturn:
        """Audit the refusal (without echoing any token), then raise."""
        self.audit.record(
            AuditEventType.ACCESS_DENIED,
            Principal(principal.kind, principal.actor_id),
            application_id,
            {"action": "decide", "reason": str(exc)},
        )
        raise exc

    def decide(
        self,
        principal: Principal,
        application_id: UUID,
        recommendation_id: UUID,
        recommendation_version: int,
        application_fingerprint: str,
        outcome: DecisionOutcome,
        reason: str,
    ) -> ApprovalDecision:
        try:
            self.identity.require_human(principal, DECIDER_ROLES)
            if outcome is DecisionOutcome.APPROVED and principal.role not in APPROVER_ROLES:
                raise AccessDeniedError(f"role {principal.role!r} may not approve")
        except AccessDeniedError as exc:
            self._refuse(principal, application_id, exc)
        if not reason or not reason.strip():
            raise ApprovalError("a reason is required")
        app, version = self.repos.applications.get(application_id)
        if app.status is not S.PENDING_HUMAN_REVIEW:
            self._refuse(
                principal,
                application_id,
                ApprovalError(f"application is {app.status.value}, not pending human review"),
            )
        rec = self.repos.recommendations.latest(application_id)
        if rec is None or rec.recommendation_id != recommendation_id:
            self._refuse(
                principal, application_id, StaleApprovalError("not the latest recommendation")
            )
        if rec.version != recommendation_version:
            self._refuse(
                principal, application_id, StaleApprovalError("recommendation version mismatch")
            )
        live = current_fingerprint(self.repos, application_id)
        if not (live == rec.application_fingerprint == application_fingerprint):
            self._refuse(
                principal,
                application_id,
                StaleApprovalError("application data changed since review"),
            )
        policy = self.repos.case_data.get_assessment(
            application_id, "policy_evaluation", PolicyEvaluation
        )
        if policy is None or not policy.eligible_under_policy:
            self._refuse(
                principal, application_id, ApprovalError("no passing policy evaluation on record")
            )

        decision = ApprovalDecision(
            decision_id=uuid4(),
            application_id=application_id,
            recommendation_id=recommendation_id,
            recommendation_version=rec.version,
            application_fingerprint=live,
            outcome=outcome,
            decided_by=principal.display_name or principal.actor_id,
            reason=reason.strip(),
            decided_at=self.clock(),
        )
        override = (
            outcome is DecisionOutcome.APPROVED
            and rec.outcome is not RecommendationOutcome.RECOMMEND_APPROVE
        )
        with self.repos.db.transaction():
            self.repos.approvals.add(decision)  # unique per recommendation: no double decisions
            self.audit.record(
                AuditEventType.HUMAN_DECISION_RECORDED,
                principal,
                application_id,
                {
                    "decision_id": str(decision.decision_id),
                    "recommendation_id": str(recommendation_id),
                    "recommendation_version": rec.version,
                    "outcome": outcome.value,
                    "recommended": rec.outcome.value,
                    "override_of_recommendation": override,
                },
            )
            self.lifecycle.apply_decision(
                application_id,
                _TARGET[outcome],
                principal,
                version,
                {"decision_id": str(decision.decision_id)},
            )
        return decision
