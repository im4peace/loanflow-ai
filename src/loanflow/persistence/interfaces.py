"""Repository ports. Services depend on these, not on SQLite."""

from abc import ABC, abstractmethod
from typing import TypeVar
from uuid import UUID

from pydantic import BaseModel

from loanflow.domain.enums import ApplicationStatus
from loanflow.domain.models import (
    AgentExecution,
    Applicant,
    ApprovalDecision,
    AuditEvent,
    CreditReport,
    IncomeAssessment,
    LoanApplication,
    UnderwritingRecommendation,
)
from loanflow.domain.records import IntegrationCallRecord, StoredDocument

M = TypeVar("M", bound=BaseModel)


class ApplicantRepository(ABC):
    @abstractmethod
    def add(self, applicant: Applicant) -> None: ...
    @abstractmethod
    def get(self, applicant_id: UUID) -> Applicant: ...


class ApplicationRepository(ABC):
    @abstractmethod
    def add(self, application: LoanApplication) -> None: ...
    @abstractmethod
    def get(self, application_id: UUID) -> tuple[LoanApplication, int]:
        """Return (application, version)."""

    @abstractmethod
    def update_status(
        self, application_id: UUID, status: ApplicationStatus, expected_version: int
    ) -> int:
        """Compare-and-set on version. Returns the new version."""

    @abstractmethod
    def update_material(self, application: LoanApplication, expected_version: int) -> int: ...
    @abstractmethod
    def list_by_status(self, status: ApplicationStatus) -> list[LoanApplication]: ...


class CaseDataRepository(ABC):
    """Credit reports, income assessments and agent assessment outputs."""

    @abstractmethod
    def put_credit_report(self, report: CreditReport) -> None: ...
    @abstractmethod
    def get_credit_report(self, applicant_id: UUID) -> CreditReport | None: ...
    @abstractmethod
    def put_income_assessment(self, assessment: IncomeAssessment) -> None: ...
    @abstractmethod
    def get_income_assessment(self, applicant_id: UUID) -> IncomeAssessment | None: ...
    @abstractmethod
    def put_assessment(self, application_id: UUID, kind: str, value: BaseModel) -> None: ...
    @abstractmethod
    def get_assessment(self, application_id: UUID, kind: str, model_cls: type[M]) -> M | None: ...


class RecommendationRepository(ABC):
    @abstractmethod
    def add(self, rec: UnderwritingRecommendation) -> UnderwritingRecommendation:
        """Persist, assigning the next version number for the application."""

    @abstractmethod
    def get(self, recommendation_id: UUID) -> UnderwritingRecommendation: ...
    @abstractmethod
    def latest(self, application_id: UUID) -> UnderwritingRecommendation | None: ...


class ApprovalRepository(ABC):
    @abstractmethod
    def add(self, decision: ApprovalDecision) -> None: ...
    @abstractmethod
    def for_application(self, application_id: UUID) -> list[ApprovalDecision]: ...


class ExecutionRepository(ABC):
    @abstractmethod
    def begin(self, execution: AgentExecution) -> None:
        """Insert a RUNNING record. Raises DuplicateRecordError if a live one has the same key."""

    @abstractmethod
    def finish(self, execution: AgentExecution, output_json: str | None) -> None: ...
    @abstractmethod
    def find_succeeded(self, key: str) -> tuple[AgentExecution, str | None] | None: ...
    @abstractmethod
    def find_running(self, key: str) -> AgentExecution | None: ...
    @abstractmethod
    def list_for_application(self, application_id: UUID) -> list[AgentExecution]: ...


class WorkflowStateRepository(ABC):
    @abstractmethod
    def get(self, application_id: UUID) -> tuple[dict, int] | None: ...
    @abstractmethod
    def save(self, application_id: UUID, state: dict, expected_version: int | None) -> int:
        """expected_version=None means create. Returns the new version."""


class AuditRepository(ABC):
    @abstractmethod
    def append(self, event: AuditEvent) -> AuditEvent: ...
    @abstractmethod
    def head(self) -> tuple[int, str] | None: ...
    @abstractmethod
    def list(self, application_id: UUID | None = None) -> list[AuditEvent]: ...


class IntegrationRepository(ABC):
    @abstractmethod
    def add(self, record: IntegrationCallRecord, response_json: str | None) -> None:
        """Raises DuplicateRecordError if a succeeded call with the same key exists."""

    @abstractmethod
    def find_succeeded(self, key: str) -> tuple[IntegrationCallRecord, str] | None: ...
    @abstractmethod
    def list_for_application(self, application_id: UUID) -> list[IntegrationCallRecord]: ...


class DocumentRepository(ABC):
    @abstractmethod
    def add(self, doc: StoredDocument, content: bytes) -> None: ...
    @abstractmethod
    def list_for_application(self, application_id: UUID) -> list[tuple[StoredDocument, bytes]]: ...


class DedupeRepository(ABC):
    @abstractmethod
    def get(self, key: str) -> UUID | None: ...
    @abstractmethod
    def put(self, key: str, application_id: UUID) -> None:
        """Insert or replace the mapping."""
