"""Document intake: validate and store an uploaded (synthetic) PDF; audit ids and sizes only."""

from collections.abc import Callable
from datetime import datetime
from uuid import UUID, uuid4

from loanflow.documents.errors import DocumentLimitError
from loanflow.documents.limits import DocumentLimits, validate_upload
from loanflow.domain.enums import ApplicationStatus, AuditEventType
from loanflow.domain.records import StoredDocument
from loanflow.persistence.container import Repositories
from loanflow.timeutil import now_dubai
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.checkpoint import CheckpointStore
from loanflow.workflow.identity import SYSTEM
from loanflow.workflow.lifecycle_service import LifecycleService


class DocumentService:
    def __init__(
        self,
        repos: Repositories,
        lifecycle: LifecycleService,
        audit: AuditLogger,
        limits: DocumentLimits | None = None,
        clock: Callable[[], datetime] = now_dubai,
    ) -> None:
        self.repos, self.lifecycle, self.audit = repos, lifecycle, audit
        self.limits, self.clock = limits or DocumentLimits(), clock
        self.checkpoints = CheckpointStore(repos)

    def add(self, application_id: UUID, filename: str, data: bytes) -> StoredDocument:
        """Raises a DocumentError subclass for unsafe names, wrong types or oversize files.
        Identical content for the same application is rejected (DuplicateRecordError)."""
        safe, digest = validate_upload(filename, data, self.limits)
        existing = self.repos.documents.list_for_application(application_id)
        if len(existing) >= self.limits.max_documents:
            raise DocumentLimitError(
                f"at most {self.limits.max_documents} documents per application"
            )
        doc = StoredDocument(
            document_id=uuid4(), application_id=application_id, safe_name=safe, sha256=digest,
            size_bytes=len(data), uploaded_at=self.clock(),
        )  # fmt: skip
        with self.repos.db.transaction():
            self.repos.documents.add(doc, bytes(data))  # DuplicateRecordError if same content
            self.audit.record(
                AuditEventType.DOCUMENT_RECEIVED,
                SYSTEM,
                application_id,
                {"document_id": str(doc.document_id), "size_bytes": doc.size_bytes},
            )
            app, _ = self.repos.applications.get(application_id)
            if app.status is ApplicationStatus.RETURNED_FOR_INFORMATION:
                self.lifecycle.transition(
                    application_id, ApplicationStatus.SUBMITTED, SYSTEM, "document supplied"
                )
                cp = self.checkpoints.load(application_id)
                self.checkpoints.reset(application_id, cp[0].correlation_id if cp else str(uuid4()))
        return doc
