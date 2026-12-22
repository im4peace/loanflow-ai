"""Persistence-aware wrapper around adapters: idempotency, duplicate prevention, sanitized audit.

Adapters stay pure. The gateway (main thread only) looks up a previously SUCCEEDED identical call,
otherwise invokes the adapter (possibly several in parallel) and records the outcome. Failed calls
are recorded but do not block a later retry.
"""

import hashlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from loanflow.domain.enums import AuditEventType
from loanflow.domain.fingerprint import canonical_json
from loanflow.domain.records import IntegrationCallRecord
from loanflow.integrations.base import (
    Adapter,
    IntegrationRequest,
    IntegrationResponse,
    Invocation,
)
from loanflow.persistence.container import Repositories
from loanflow.persistence.errors import DuplicateRecordError
from loanflow.timeutil import now_dubai
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.identity import SYSTEM


@dataclass(frozen=True)
class IntegrationOutcome:
    adapter: str
    response: IntegrationResponse | None
    error_class: str | None
    retryable: bool
    attempts: int
    latency_ms: int
    call_id: UUID
    from_cache: bool
    scenario: str

    @property
    def ok(self) -> bool:
        return self.response is not None

    @property
    def provenance(self) -> str:
        """Evidence reference attached to anything derived from this call."""
        return f"integration:{self.adapter}:{self.call_id}"


def idempotency_key(adapter: Adapter, application_id: UUID, request: IntegrationRequest) -> str:
    digest = hashlib.sha256(canonical_json(request.idempotency_material()).encode()).hexdigest()
    return f"{adapter.name}:{application_id}:{digest}"


class IntegrationGateway:
    def __init__(
        self,
        repos: Repositories,
        audit: AuditLogger,
        clock: Callable[[], datetime] = now_dubai,
    ) -> None:
        self.repos, self.audit, self.clock = repos, audit, clock

    # -- cache --
    def lookup(self, adapter: Adapter, request: IntegrationRequest, application_id: UUID):
        found = self.repos.integrations.find_succeeded(
            idempotency_key(adapter, application_id, request)
        )
        if not found:
            return None
        rec, blob = found
        return IntegrationOutcome(
            adapter.name,
            adapter.response_model.model_validate_json(blob),
            None,
            False,
            rec.attempts,
            rec.latency_ms,
            rec.call_id,
            True,
            rec.scenario,
        )

    # -- recording --
    def record(
        self, adapter: Adapter, request: IntegrationRequest, application_id: UUID, inv: Invocation
    ) -> IntegrationOutcome:
        key = idempotency_key(adapter, application_id, request)
        rec = IntegrationCallRecord(
            call_id=uuid4(),
            application_id=application_id,
            adapter=adapter.name,
            idempotency_key=key,
            status="succeeded" if inv.ok else "failed",
            correlation_id=inv.correlation_id,
            attempts=inv.attempts,
            latency_ms=inv.latency_ms,
            error_class=inv.error_class,
            scenario=inv.scenario,
            created_at=self.clock(),
        )
        blob = inv.response.model_dump_json() if inv.response else None
        details = {
            "adapter": adapter.name,
            "simulated": adapter.simulated,
            "call_id": str(rec.call_id),
            "correlation_id": inv.correlation_id,
            "status": rec.status,
            "attempts": inv.attempts,
            "latency_ms": inv.latency_ms,
            "error_class": inv.error_class,
            "scenario": inv.scenario,
        }
        if inv.response is not None:  # only allow-listed, non-sensitive fields reach the audit log
            for f in adapter.audit_fields:
                details[f"resp_{f}"] = str(getattr(inv.response, f))
        try:
            with self.repos.db.transaction():
                self.repos.integrations.add(rec, blob)
                self.audit.record(
                    AuditEventType.INTEGRATION_CALLED, SYSTEM, application_id, details
                )
        except DuplicateRecordError:  # lost a race to an identical successful call: reuse it
            cached = self.lookup(adapter, request, application_id)
            if cached:
                return cached
            raise
        return IntegrationOutcome(
            adapter.name, inv.response, inv.error_class, inv.retryable, inv.attempts,
            inv.latency_ms, rec.call_id, False, inv.scenario,
        )  # fmt: skip

    # -- public calls --
    def call(
        self, adapter: Adapter, request: IntegrationRequest, application_id: UUID
    ) -> IntegrationOutcome:
        cached = self.lookup(adapter, request, application_id)
        if cached:
            return cached
        return self.record(adapter, request, application_id, adapter.invoke(request))

    def call_many(
        self, calls: list[tuple[Adapter, IntegrationRequest]], application_id: UUID
    ) -> list[IntegrationOutcome]:
        """Invoke independent adapters concurrently. Only the pure adapter work runs in threads;
        every database write happens afterwards on the calling thread, in input order."""
        results: list[IntegrationOutcome | None] = [
            self.lookup(a, r, application_id) for a, r in calls
        ]
        pending = [i for i, r in enumerate(results) if r is None]
        if pending:
            with ThreadPoolExecutor(max_workers=len(pending), thread_name_prefix="verify") as pool:
                futures = {i: pool.submit(calls[i][0].invoke, calls[i][1]) for i in pending}
                invocations = {i: f.result() for i, f in futures.items()}
            for i in pending:
                adapter, req = calls[i]
                results[i] = self.record(adapter, req, application_id, invocations[i])
        return [r for r in results if r is not None]
