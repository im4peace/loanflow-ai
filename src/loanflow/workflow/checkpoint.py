"""Workflow checkpoints persisted after every node so a run can resume after a crash."""

from uuid import UUID

from pydantic import BaseModel, Field

from loanflow.persistence.container import Repositories


class WorkflowCheckpoint(BaseModel):
    application_id: str
    correlation_id: str
    completed: list[str] = Field(default_factory=list)
    routes: dict[str, str] = Field(default_factory=dict)  # step -> route taken
    status: str = "running"  # running | awaiting_human | ineligible | needs_information | failed
    last_error: str = ""
    note: str = ""
    governance_ok: bool | None = None


class CheckpointStore:
    def __init__(self, repos: Repositories) -> None:
        self.repo = repos.workflow

    def load(self, application_id: UUID) -> tuple[WorkflowCheckpoint, int] | None:
        got = self.repo.get(application_id)
        return (WorkflowCheckpoint.model_validate(got[0]), got[1]) if got else None

    def save(self, cp: WorkflowCheckpoint) -> None:
        aid = UUID(cp.application_id)
        current = self.repo.get(aid)
        self.repo.save(aid, cp.model_dump(), current[1] if current else None)

    def reset(self, application_id: UUID, correlation_id: str) -> None:
        self.save(
            WorkflowCheckpoint(application_id=str(application_id), correlation_id=correlation_id)
        )
