"""Reusable agent abstraction and the runner that gives every execution the same guarantees:
idempotency, retries, timeout, data-minimised records, and an audit event.

Agents are PURE with respect to persistence: ``execute`` receives a typed input and returns a typed
output. Only ``AgentRunner`` touches the database, always from the calling thread.
"""

import hashlib
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Generic, TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel

from loanflow.domain.enums import AgentName, AuditEventType, ExecutionStatus
from loanflow.domain.errors import LoanFlowError
from loanflow.domain.fingerprint import canonical_json
from loanflow.domain.models import AgentExecution
from loanflow.llm.base import LLMError, TokenUsage
from loanflow.llm.safety import safe_error
from loanflow.persistence.container import Repositories
from loanflow.persistence.errors import DuplicateRecordError
from loanflow.timeutil import now_dubai
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.identity import agent_principal

In = TypeVar("In", bound=BaseModel)
Out = TypeVar("Out", bound=BaseModel)


class RetryableAgentError(LoanFlowError):
    """Transient failure; the runner may retry within the agent's retry limit."""


class DuplicateExecutionError(LoanFlowError):
    """An identical execution is already running."""


@dataclass
class AgentOutcome(Generic[Out]):
    output: Out
    model_id: str | None = None
    provider: str = "none"
    usage: TokenUsage = field(default_factory=TokenUsage)


@dataclass
class AgentResult(Generic[Out]):
    execution: AgentExecution
    output: Out | None
    deduplicated: bool = False

    @property
    def ok(self) -> bool:
        return self.execution.status is ExecutionStatus.SUCCEEDED and self.output is not None


class BaseAgent(ABC, Generic[In, Out]):
    name: AgentName
    output_model: type[Out]
    max_retries: int = 1
    timeout_s: float = 10.0

    @abstractmethod
    def execute(self, inp: In) -> AgentOutcome[Out]:
        """Do the work. Must not write to the database."""

    def summarize_input(self, application_id: UUID, inp: In) -> str:
        """Data-minimised description for logs: identifiers and counts only, never raw content."""
        return f"application={application_id}"

    def summarize_output(self, out: Out) -> str:
        return type(out).__name__

    def evidence_refs(self, application_id: UUID, inp: In) -> list[str]:
        return [f"application:{application_id}"]

    def input_fingerprint(self, inp: In) -> str:
        return hashlib.sha256(canonical_json(inp.model_dump(mode="json")).encode()).hexdigest()


class AgentRunner:
    def __init__(
        self,
        repos: Repositories,
        audit: AuditLogger,
        clock: Callable[[], datetime] = now_dubai,
        sleep: Callable[[float], None] = time.sleep,
        backoff_s: float = 0.0,
        stale_after_s: float = 300.0,
    ) -> None:
        self.repos, self.audit, self.clock, self._sleep = repos, audit, clock, sleep
        self.backoff_s, self.stale_after = backoff_s, timedelta(seconds=stale_after_s)

    def run(
        self, agent: BaseAgent[In, Out], application_id: UUID, correlation_id: str, inp: In
    ) -> AgentResult[Out]:
        key = f"{agent.name.value}:{application_id}:{agent.input_fingerprint(inp)}"
        started = self.clock()
        cached = self.repos.executions.find_succeeded(key)
        if cached and cached[1]:
            return AgentResult(cached[0], agent.output_model.model_validate_json(cached[1]), True)
        self._reap_stale(key, application_id)
        base = AgentExecution(
            execution_id=uuid4(),
            application_id=application_id,
            agent=agent.name,
            status=ExecutionStatus.RUNNING,
            started_at=started,
            correlation_id=correlation_id,
            input_summary=agent.summarize_input(application_id, inp),
            evidence_refs=agent.evidence_refs(application_id, inp),
            idempotency_key=key,
        )
        try:
            self.repos.executions.begin(base)
        except DuplicateRecordError as exc:  # another live execution or a race on a succeeded key
            raise DuplicateExecutionError(f"{agent.name.value} already executing/executed") from exc

        status, error, outcome, retries = ExecutionStatus.FAILED, None, None, 0
        for attempt in range(agent.max_retries + 1):
            retries = attempt
            try:
                outcome = self._call(agent, inp)
                status, error = ExecutionStatus.SUCCEEDED, None
                break
            except FutureTimeout:
                status, error = ExecutionStatus.TIMED_OUT, f"timed out after {agent.timeout_s}s"
            except (RetryableAgentError, LLMError) as exc:
                status, error = ExecutionStatus.FAILED, safe_error(exc)
                if isinstance(exc, LLMError) and not exc.retryable:
                    break
            except Exception as exc:  # noqa: BLE001 - any agent bug must fail safe, not crash the run
                status, error = ExecutionStatus.FAILED, safe_error(exc)
                break
            if attempt < agent.max_retries and self.backoff_s:
                self._sleep(self.backoff_s * (attempt + 1))
        if (
            status is not ExecutionStatus.SUCCEEDED
            and retries == agent.max_retries
            and agent.max_retries
        ):
            error = f"retries exhausted ({agent.max_retries}): {error}"

        finished = self.clock()
        final = base.model_copy(
            update={
                "status": status,
                "finished_at": finished,
                "error": error,
                "retry_count": retries,
                "duration_ms": max(0, int((finished - started).total_seconds() * 1000)),
                "llm_provider": outcome.provider if outcome else "none",
                "model_id": outcome.model_id if outcome else None,
                "prompt_tokens": outcome.usage.prompt_tokens if outcome else 0,
                "completion_tokens": outcome.usage.completion_tokens if outcome else 0,
                "output_summary": agent.summarize_output(outcome.output) if outcome else "",
            }
        )
        with self.repos.db.transaction():
            self.repos.executions.finish(
                final, outcome.output.model_dump_json() if outcome else None
            )
            self.audit.record(
                AuditEventType.AGENT_EXECUTED,
                agent_principal(agent.name),
                application_id,
                {
                    "execution_id": str(final.execution_id),
                    "correlation_id": correlation_id,
                    "status": status.value,
                    "retry_count": retries,
                    "model_id": final.model_id,
                },
            )
        return AgentResult(final, outcome.output if outcome else None)

    def _call(self, agent: BaseAgent[In, Out], inp: In) -> AgentOutcome[Out]:
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"agent-{agent.name.value}")
        try:
            return pool.submit(agent.execute, inp).result(timeout=agent.timeout_s)
        finally:
            # A timed-out worker cannot be killed in Python; it is abandoned (result ignored).
            pool.shutdown(wait=False, cancel_futures=True)

    def _reap_stale(self, key: str, application_id: UUID) -> None:
        running = self.repos.executions.find_running(key)
        if running is None:
            return
        if self.clock() - running.started_at < self.stale_after:
            raise DuplicateExecutionError("an identical execution is still running")
        dead = running.model_copy(
            update={
                "status": ExecutionStatus.FAILED,
                "finished_at": self.clock(),
                "error": "abandoned: presumed crashed before completion",
            }
        )
        self.repos.executions.finish(dead, None)
