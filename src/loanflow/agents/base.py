"""Reusable agent abstraction.

Agents are PURE with respect to persistence: ``execute`` receives a typed input and returns a typed
output. Only ``agents.runner.AgentRunner`` touches the database, from the calling thread.
"""

import hashlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel

from loanflow.domain.enums import AgentName, ExecutionStatus
from loanflow.domain.errors import LoanFlowError
from loanflow.domain.fingerprint import canonical_json
from loanflow.domain.models import AgentExecution
from loanflow.llm.base import TokenUsage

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
