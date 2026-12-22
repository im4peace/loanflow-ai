"""SQLite implementations. Every statement is parameterized; values never touch SQL text."""

import json
import sqlite3
from uuid import UUID

from pydantic import BaseModel

from loanflow.domain.enums import ApplicationStatus
from loanflow.domain.models import (
    GENESIS_HASH,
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
from loanflow.persistence import interfaces as i
from loanflow.persistence.db import Database
from loanflow.persistence.errors import (
    ConcurrencyError,
    DuplicateRecordError,
    NotFoundError,
)


def _json(model: BaseModel) -> str:
    return model.model_dump_json()


class _Base:
    def __init__(self, db: Database) -> None:
        self.db = db

    def _insert(self, sql: str, params: tuple, what: str) -> None:
        try:
            with self.db.transaction() as c:
                c.execute(sql, params)
        except sqlite3.IntegrityError as exc:
            raise DuplicateRecordError(f"{what} already exists or violates a constraint") from exc

    def _one(self, sql: str, params: tuple, what: str) -> sqlite3.Row:
        row = self.db.conn.execute(sql, params).fetchone()
        if row is None:
            raise NotFoundError(f"{what} not found")
        return row


class SqliteApplicantRepository(_Base, i.ApplicantRepository):
    def add(self, applicant: Applicant) -> None:
        self._insert(
            "INSERT INTO applicants VALUES (?, ?)",
            (str(applicant.applicant_id), _json(applicant)),
            "applicant",
        )

    def get(self, applicant_id: UUID) -> Applicant:
        row = self._one(
            "SELECT payload FROM applicants WHERE applicant_id = ?",
            (str(applicant_id),),
            "applicant",
        )
        return Applicant.model_validate_json(row["payload"])


class SqliteApplicationRepository(_Base, i.ApplicationRepository):
    def add(self, application: LoanApplication) -> None:
        self._insert(
            "INSERT INTO applications VALUES (?, ?, ?, 1, ?)",
            (
                str(application.application_id),
                str(application.applicant_id),
                application.status.value,
                _json(application),
            ),
            "application",
        )

    def get(self, application_id: UUID) -> tuple[LoanApplication, int]:
        row = self._one(
            "SELECT status, version, payload FROM applications WHERE application_id = ?",
            (str(application_id),),
            "application",
        )
        app = LoanApplication.model_validate_json(row["payload"])
        return app.model_copy(update={"status": ApplicationStatus(row["status"])}), row["version"]

    def _cas(self, application: LoanApplication, expected: int) -> int:
        with self.db.transaction() as c:
            cur = c.execute(
                "UPDATE applications SET status = ?, payload = ?, version = version + 1 "
                "WHERE application_id = ? AND version = ?",
                (
                    application.status.value,
                    _json(application),
                    str(application.application_id),
                    expected,
                ),
            )
            if cur.rowcount != 1:
                exists = c.execute(
                    "SELECT 1 FROM applications WHERE application_id = ?",
                    (str(application.application_id),),
                ).fetchone()
                if not exists:
                    raise NotFoundError("application not found")
                raise ConcurrencyError("application was modified concurrently")
        return expected + 1

    def update_status(
        self, application_id: UUID, status: ApplicationStatus, expected_version: int
    ) -> int:
        app, _ = self.get(application_id)
        return self._cas(app.model_copy(update={"status": status}), expected_version)

    def update_material(self, application: LoanApplication, expected_version: int) -> int:
        return self._cas(application, expected_version)

    def list_by_status(self, status: ApplicationStatus) -> list[LoanApplication]:
        rows = self.db.conn.execute(
            "SELECT payload FROM applications WHERE status = ? ORDER BY application_id",
            (status.value,),
        )
        return [
            LoanApplication.model_validate_json(r["payload"]).model_copy(update={"status": status})
            for r in rows
        ]


class SqliteCaseDataRepository(_Base, i.CaseDataRepository):
    def _upsert(self, sql: str, params: tuple) -> None:
        with self.db.transaction() as c:
            c.execute(sql, params)

    def put_credit_report(self, report: CreditReport) -> None:
        self._upsert(
            "INSERT INTO credit_reports VALUES (?, ?) ON CONFLICT(applicant_id) "
            "DO UPDATE SET payload = excluded.payload",
            (str(report.applicant_id), _json(report)),
        )

    def get_credit_report(self, applicant_id: UUID) -> CreditReport | None:
        row = self.db.conn.execute(
            "SELECT payload FROM credit_reports WHERE applicant_id = ?", (str(applicant_id),)
        ).fetchone()
        return CreditReport.model_validate_json(row["payload"]) if row else None

    def put_income_assessment(self, assessment: IncomeAssessment) -> None:
        self._upsert(
            "INSERT INTO income_assessments VALUES (?, ?) ON CONFLICT(applicant_id) "
            "DO UPDATE SET payload = excluded.payload",
            (str(assessment.applicant_id), _json(assessment)),
        )

    def get_income_assessment(self, applicant_id: UUID) -> IncomeAssessment | None:
        row = self.db.conn.execute(
            "SELECT payload FROM income_assessments WHERE applicant_id = ?", (str(applicant_id),)
        ).fetchone()
        return IncomeAssessment.model_validate_json(row["payload"]) if row else None

    def put_assessment(self, application_id: UUID, kind: str, value: BaseModel) -> None:
        self._upsert(
            "INSERT INTO assessments VALUES (?, ?, ?) ON CONFLICT(application_id, kind) "
            "DO UPDATE SET payload = excluded.payload",
            (str(application_id), kind, _json(value)),
        )

    def get_assessment(self, application_id: UUID, kind: str, model_cls: type[i.M]) -> i.M | None:
        row = self.db.conn.execute(
            "SELECT payload FROM assessments WHERE application_id = ? AND kind = ?",
            (str(application_id), kind),
        ).fetchone()
        return model_cls.model_validate_json(row["payload"]) if row else None


class SqliteRecommendationRepository(_Base, i.RecommendationRepository):
    def add(self, rec: UnderwritingRecommendation) -> UnderwritingRecommendation:
        with self.db.transaction() as c:
            row = c.execute(
                "SELECT COALESCE(MAX(version), 0) AS v FROM recommendations "
                "WHERE application_id = ?",
                (str(rec.application_id),),
            ).fetchone()
            versioned = rec.model_copy(update={"version": row["v"] + 1})
            try:
                c.execute(
                    "INSERT INTO recommendations VALUES (?, ?, ?, ?)",
                    (
                        str(versioned.recommendation_id),
                        str(versioned.application_id),
                        versioned.version,
                        _json(versioned),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise DuplicateRecordError("recommendation already exists") from exc
        return versioned

    def get(self, recommendation_id: UUID) -> UnderwritingRecommendation:
        row = self._one(
            "SELECT payload FROM recommendations WHERE recommendation_id = ?",
            (str(recommendation_id),),
            "recommendation",
        )
        return UnderwritingRecommendation.model_validate_json(row["payload"])

    def latest(self, application_id: UUID) -> UnderwritingRecommendation | None:
        row = self.db.conn.execute(
            "SELECT payload FROM recommendations WHERE application_id = ? "
            "ORDER BY version DESC LIMIT 1",
            (str(application_id),),
        ).fetchone()
        return UnderwritingRecommendation.model_validate_json(row["payload"]) if row else None


class SqliteApprovalRepository(_Base, i.ApprovalRepository):
    def add(self, decision: ApprovalDecision) -> None:
        self._insert(
            "INSERT INTO approval_decisions VALUES (?, ?, ?, ?)",
            (
                str(decision.decision_id),
                str(decision.application_id),
                str(decision.recommendation_id),
                _json(decision),
            ),
            "approval decision for this recommendation",
        )

    def for_application(self, application_id: UUID) -> list[ApprovalDecision]:
        rows = self.db.conn.execute(
            "SELECT payload FROM approval_decisions WHERE application_id = ? ORDER BY rowid",
            (str(application_id),),
        )
        return [ApprovalDecision.model_validate_json(r["payload"]) for r in rows]


class SqliteExecutionRepository(_Base, i.ExecutionRepository):
    def begin(self, execution: AgentExecution) -> None:
        self._insert(
            "INSERT INTO agent_executions VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
            (
                str(execution.execution_id),
                str(execution.application_id),
                execution.agent.value,
                execution.idempotency_key,
                execution.status.value,
                execution.started_at.isoformat(),
                _json(execution),
            ),
            "live execution with this idempotency key",
        )

    def finish(self, execution: AgentExecution, output_json: str | None) -> None:
        with self.db.transaction() as c:
            cur = c.execute(
                "UPDATE agent_executions SET status = ?, payload = ?, output_json = ? "
                "WHERE execution_id = ?",
                (
                    execution.status.value,
                    _json(execution),
                    output_json,
                    str(execution.execution_id),
                ),
            )
            if cur.rowcount != 1:
                raise NotFoundError("execution not found")

    def _find(self, key: str, status: str) -> sqlite3.Row | None:
        return self.db.conn.execute(
            "SELECT payload, output_json FROM agent_executions "
            "WHERE idempotency_key = ? AND status = ?",
            (key, status),
        ).fetchone()

    def find_succeeded(self, key: str) -> tuple[AgentExecution, str | None] | None:
        row = self._find(key, "succeeded")
        return (
            (AgentExecution.model_validate_json(row["payload"]), row["output_json"])
            if row
            else None
        )

    def find_running(self, key: str) -> AgentExecution | None:
        row = self._find(key, "running")
        return AgentExecution.model_validate_json(row["payload"]) if row else None

    def list_for_application(self, application_id: UUID) -> list[AgentExecution]:
        rows = self.db.conn.execute(
            "SELECT payload FROM agent_executions WHERE application_id = ? "
            "ORDER BY started_at, rowid",
            (str(application_id),),
        )
        return [AgentExecution.model_validate_json(r["payload"]) for r in rows]


class SqliteWorkflowStateRepository(_Base, i.WorkflowStateRepository):
    def get(self, application_id: UUID) -> tuple[dict, int] | None:
        row = self.db.conn.execute(
            "SELECT payload, version FROM workflow_state WHERE application_id = ?",
            (str(application_id),),
        ).fetchone()
        return (json.loads(row["payload"]), row["version"]) if row else None

    def save(self, application_id: UUID, state: dict, expected_version: int | None) -> int:
        blob = json.dumps(state, sort_keys=True)
        with self.db.transaction() as c:
            if expected_version is None:
                try:
                    c.execute(
                        "INSERT INTO workflow_state VALUES (?, 1, ?)", (str(application_id), blob)
                    )
                except sqlite3.IntegrityError as exc:
                    raise DuplicateRecordError("workflow state already exists") from exc
                return 1
            cur = c.execute(
                "UPDATE workflow_state SET payload = ?, version = version + 1 "
                "WHERE application_id = ? AND version = ?",
                (blob, str(application_id), expected_version),
            )
            if cur.rowcount != 1:
                raise ConcurrencyError("workflow state was modified concurrently")
        return expected_version + 1


class SqliteAuditRepository(_Base, i.AuditRepository):
    """Append-only, hash-chained log. See docs/AUDIT_AND_TRACEABILITY.md for guarantees/limits."""

    def append(self, event: AuditEvent) -> AuditEvent:
        with self.db.transaction() as c:  # BEGIN IMMEDIATE serializes concurrent appenders
            head = c.execute(
                "SELECT sequence, event_hash FROM audit_events ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            seq = (head["sequence"] + 1) if head else 1
            prev = head["event_hash"] if head else GENESIS_HASH
            sealed = event.model_copy(
                update={"sequence": seq, "prev_hash": prev, "event_hash": ""}
            ).sealed()
            try:
                c.execute(
                    "INSERT INTO audit_events VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        seq,
                        str(sealed.event_id),
                        str(sealed.application_id) if sealed.application_id else None,
                        prev,
                        sealed.event_hash,
                        _json(sealed),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise DuplicateRecordError("audit event already recorded") from exc
        return sealed

    def head(self) -> tuple[int, str] | None:
        row = self.db.conn.execute(
            "SELECT sequence, event_hash FROM audit_events ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        return (row["sequence"], row["event_hash"]) if row else None

    def list(self, application_id: UUID | None = None) -> list[AuditEvent]:
        if application_id is None:
            rows = self.db.conn.execute("SELECT payload FROM audit_events ORDER BY sequence")
        else:
            rows = self.db.conn.execute(
                "SELECT payload FROM audit_events WHERE application_id = ? ORDER BY sequence",
                (str(application_id),),
            )
        return [AuditEvent.model_validate_json(r["payload"]) for r in rows]


class SqliteIntegrationRepository(_Base, i.IntegrationRepository):
    def add(self, record: IntegrationCallRecord, response_json: str | None) -> None:
        self._insert(
            "INSERT INTO integration_calls VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(record.call_id),
                str(record.application_id),
                record.adapter,
                record.idempotency_key,
                record.status,
                record.created_at.isoformat(),
                _json(record),
                response_json,
            ),
            "succeeded integration call with this key",
        )

    def find_succeeded(self, key: str) -> tuple[IntegrationCallRecord, str] | None:
        row = self.db.conn.execute(
            "SELECT payload, response_json FROM integration_calls "
            "WHERE idempotency_key = ? AND status = 'succeeded'",
            (key,),
        ).fetchone()
        if not row:
            return None
        return IntegrationCallRecord.model_validate_json(row["payload"]), row["response_json"]

    def list_for_application(self, application_id: UUID) -> list[IntegrationCallRecord]:
        rows = self.db.conn.execute(
            "SELECT payload FROM integration_calls WHERE application_id = ? "
            "ORDER BY created_at, rowid",
            (str(application_id),),
        )
        return [IntegrationCallRecord.model_validate_json(r["payload"]) for r in rows]


class SqliteDocumentRepository(_Base, i.DocumentRepository):
    def add(self, doc: StoredDocument, content: bytes) -> None:
        self._insert(
            "INSERT INTO documents VALUES (?, ?, ?, ?, ?)",
            (str(doc.document_id), str(doc.application_id), doc.sha256, _json(doc), content),
            "document (same content already stored for this application)",
        )

    def list_for_application(self, application_id: UUID) -> list[tuple[StoredDocument, bytes]]:
        rows = self.db.conn.execute(
            "SELECT payload, content FROM documents WHERE application_id = ? ORDER BY rowid",
            (str(application_id),),
        )
        return [
            (StoredDocument.model_validate_json(r["payload"]), bytes(r["content"])) for r in rows
        ]


class SqliteDedupeRepository(_Base, i.DedupeRepository):
    def get(self, key: str) -> UUID | None:
        row = self.db.conn.execute(
            "SELECT application_id FROM application_dedupe WHERE dedupe_key = ?", (key,)
        ).fetchone()
        return UUID(row["application_id"]) if row else None

    def put(self, key: str, application_id: UUID) -> None:
        with self.db.transaction() as c:
            c.execute(
                "INSERT INTO application_dedupe VALUES (?, ?) ON CONFLICT(dedupe_key) "
                "DO UPDATE SET application_id = excluded.application_id",
                (key, str(application_id)),
            )
