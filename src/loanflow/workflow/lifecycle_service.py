"""State transitions with authorization, optimistic concurrency and audit, in one transaction."""

from uuid import UUID

from loanflow.domain.enums import ActorType, ApplicationStatus, AuditEventType
from loanflow.domain.lifecycle import (
    InvalidTransitionError,
    UnauthorizedTransitionError,
    check_transition,
)
from loanflow.persistence.container import Repositories
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.errors import AccessDeniedError, DecisionRequiresApprovalServiceError
from loanflow.workflow.identity import IdentityService, Principal

S = ApplicationStatus


class LifecycleService:
    def __init__(self, repos: Repositories, identity: IdentityService, audit: AuditLogger) -> None:
        self.repos, self.identity, self.audit = repos, identity, audit

    def _deny(self, principal: Principal, application_id: UUID, why: str) -> None:
        self.audit.record(
            AuditEventType.ACCESS_DENIED,
            Principal(principal.kind, principal.actor_id),  # never echo the token
            application_id,
            {"reason": why},
        )

    def transition(
        self,
        application_id: UUID,
        to: ApplicationStatus,
        principal: Principal,
        reason: str = "",
        expected_version: int | None = None,
    ) -> int:
        """General transition. Binding decisions are refused here (see ApprovalService)."""
        if not self.identity.verify(principal):
            self._deny(principal, application_id, "forged human principal")
            raise AccessDeniedError("principal failed verification")
        app, version = self.repos.applications.get(application_id)
        try:
            rule = check_transition(app.status, to, principal.kind)
        except (InvalidTransitionError, UnauthorizedTransitionError) as exc:
            self._deny(
                principal, application_id, f"{app.status.value}->{to.value}: {type(exc).__name__}"
            )
            raise
        if rule.decision:
            self._deny(principal, application_id, "decision transition outside approval service")
            raise DecisionRequiresApprovalServiceError(
                f"{app.status} -> {to} is a binding decision"
            )
        return self._apply(
            app.status, to, application_id, principal, reason, expected_version or version, {}
        )

    def apply_decision(
        self,
        application_id: UUID,
        to: ApplicationStatus,
        principal: Principal,
        expected_version: int,
        details: dict,
    ) -> int:
        """Internal: called only by ApprovalService after it validated the decision."""
        app, _ = self.repos.applications.get(application_id)
        rule = check_transition(app.status, to, principal.kind)
        if not rule.decision or principal.kind is not ActorType.HUMAN:
            raise DecisionRequiresApprovalServiceError("not a human decision transition")
        return self._apply(app.status, to, application_id, principal, "", expected_version, details)

    def _apply(self, src, to, application_id, principal, reason, expected_version, extra) -> int:
        with self.repos.db.transaction():
            new_version = self.repos.applications.update_status(
                application_id, to, expected_version
            )
            self.audit.record(
                AuditEventType.STATE_TRANSITION,
                principal,
                application_id,
                {"from": src.value, "to": to.value, "reason": reason, **extra},
            )
        return new_version
