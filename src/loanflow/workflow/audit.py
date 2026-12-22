"""Helper that builds and appends audit events. Details must never carry PII or raw documents."""

from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from loanflow.domain.enums import AuditEventType
from loanflow.domain.models import AuditEvent
from loanflow.persistence.interfaces import AuditRepository
from loanflow.timeutil import now_dubai
from loanflow.workflow.identity import Principal


class AuditLogger:
    def __init__(self, repo: AuditRepository, clock: Callable[[], datetime] = now_dubai) -> None:
        self.repo, self.clock = repo, clock

    def record(
        self,
        event_type: AuditEventType,
        actor: Principal,
        application_id: UUID | None,
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        return self.repo.append(
            AuditEvent(
                event_id=uuid4(),
                application_id=application_id,
                timestamp=self.clock(),
                event_type=event_type,
                actor_type=actor.kind,
                actor_id=actor.actor_id,
                details=details or {},
            )
        )
