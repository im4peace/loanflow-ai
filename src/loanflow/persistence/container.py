"""Convenience bundle of the SQLite repositories sharing one Database."""

from dataclasses import dataclass

from loanflow.persistence import interfaces as i
from loanflow.persistence import sqlite_repos as s
from loanflow.persistence.db import Database
from loanflow.persistence.migrations import migrate


@dataclass(frozen=True)
class Repositories:
    db: Database
    applicants: i.ApplicantRepository
    applications: i.ApplicationRepository
    case_data: i.CaseDataRepository
    recommendations: i.RecommendationRepository
    approvals: i.ApprovalRepository
    executions: i.ExecutionRepository
    workflow: i.WorkflowStateRepository
    audit: i.AuditRepository
    integrations: i.IntegrationRepository
    documents: i.DocumentRepository
    dedupe: i.DedupeRepository

    @classmethod
    def sqlite(cls, db: Database | None = None, *, run_migrations: bool = True) -> "Repositories":
        db = db or Database()
        if run_migrations:
            migrate(db)
        return cls(
            db=db,
            applicants=s.SqliteApplicantRepository(db),
            applications=s.SqliteApplicationRepository(db),
            case_data=s.SqliteCaseDataRepository(db),
            recommendations=s.SqliteRecommendationRepository(db),
            approvals=s.SqliteApprovalRepository(db),
            executions=s.SqliteExecutionRepository(db),
            workflow=s.SqliteWorkflowStateRepository(db),
            audit=s.SqliteAuditRepository(db),
            integrations=s.SqliteIntegrationRepository(db),
            documents=s.SqliteDocumentRepository(db),
            dedupe=s.SqliteDedupeRepository(db),
        )
