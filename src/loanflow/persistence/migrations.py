"""Ordered, idempotent schema migrations tracked in ``schema_migrations``."""

from loanflow.persistence.db import Database
from loanflow.persistence.errors import MigrationError

MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "core_entities",
        """
        CREATE TABLE applicants (
            applicant_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE applications (
            application_id TEXT PRIMARY KEY,
            applicant_id TEXT NOT NULL REFERENCES applicants(applicant_id),
            status TEXT NOT NULL,
            version INTEGER NOT NULL,
            payload TEXT NOT NULL);
        CREATE INDEX idx_applications_status ON applications(status);
        CREATE TABLE credit_reports (
            applicant_id TEXT PRIMARY KEY REFERENCES applicants(applicant_id),
            payload TEXT NOT NULL);
        CREATE TABLE income_assessments (
            applicant_id TEXT PRIMARY KEY REFERENCES applicants(applicant_id),
            payload TEXT NOT NULL);
        CREATE TABLE assessments (
            application_id TEXT NOT NULL REFERENCES applications(application_id),
            kind TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY (application_id, kind));
        CREATE TABLE recommendations (
            recommendation_id TEXT PRIMARY KEY,
            application_id TEXT NOT NULL REFERENCES applications(application_id),
            version INTEGER NOT NULL, payload TEXT NOT NULL,
            UNIQUE (application_id, version));
        CREATE TABLE approval_decisions (
            decision_id TEXT PRIMARY KEY,
            application_id TEXT NOT NULL REFERENCES applications(application_id),
            recommendation_id TEXT NOT NULL UNIQUE REFERENCES recommendations(recommendation_id),
            payload TEXT NOT NULL);
        """,
    ),
    (
        2,
        "executions_and_workflow",
        """
        CREATE TABLE agent_executions (
            execution_id TEXT PRIMARY KEY,
            application_id TEXT NOT NULL REFERENCES applications(application_id),
            agent TEXT NOT NULL, idempotency_key TEXT NOT NULL,
            status TEXT NOT NULL, started_at TEXT NOT NULL,
            payload TEXT NOT NULL, output_json TEXT);
        CREATE UNIQUE INDEX uq_execution_live_key ON agent_executions(idempotency_key)
            WHERE status IN ('running', 'succeeded');
        CREATE TABLE workflow_state (
            application_id TEXT PRIMARY KEY REFERENCES applications(application_id),
            version INTEGER NOT NULL, payload TEXT NOT NULL);
        """,
    ),
    (
        3,
        "audit_log",
        """
        CREATE TABLE audit_events (
            sequence INTEGER PRIMARY KEY,
            event_id TEXT NOT NULL UNIQUE,
            application_id TEXT,
            prev_hash TEXT NOT NULL,
            event_hash TEXT NOT NULL UNIQUE,
            payload TEXT NOT NULL);
        CREATE INDEX idx_audit_application ON audit_events(application_id);
        CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_events
            BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
        CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_events
            BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
        """,
    ),
    (
        4,
        "integrations_documents_dedupe",
        """
        CREATE TABLE integration_calls (
            call_id TEXT PRIMARY KEY,
            application_id TEXT NOT NULL REFERENCES applications(application_id),
            adapter TEXT NOT NULL, idempotency_key TEXT NOT NULL,
            status TEXT NOT NULL, created_at TEXT NOT NULL,
            payload TEXT NOT NULL, response_json TEXT);
        CREATE UNIQUE INDEX uq_integration_success_key ON integration_calls(idempotency_key)
            WHERE status = 'succeeded';
        CREATE TABLE documents (
            document_id TEXT PRIMARY KEY,
            application_id TEXT NOT NULL REFERENCES applications(application_id),
            sha256 TEXT NOT NULL, payload TEXT NOT NULL, content BLOB NOT NULL,
            UNIQUE (application_id, sha256));
        CREATE TABLE application_dedupe (
            dedupe_key TEXT PRIMARY KEY,
            application_id TEXT NOT NULL REFERENCES applications(application_id));
        """,
    ),
    (
        5,
        "auth_ownership_idempotency",
        """
        CREATE TABLE users (
            user_id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            display_name TEXT NOT NULL,
            role TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL);
        CREATE TABLE sessions (
            session_id TEXT PRIMARY KEY,
            token_hash TEXT NOT NULL UNIQUE,
            user_id TEXT NOT NULL REFERENCES users(user_id),
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            revoked_at TEXT);
        CREATE TABLE login_attempts (
            attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,
            attempted_at TEXT NOT NULL,
            succeeded INTEGER NOT NULL);
        CREATE INDEX idx_login_attempts_subject ON login_attempts(subject, attempted_at);
        CREATE TABLE application_owners (
            application_id TEXT PRIMARY KEY REFERENCES applications(application_id),
            user_id TEXT NOT NULL REFERENCES users(user_id));
        CREATE TABLE api_idempotency (
            user_id TEXT NOT NULL, idem_key TEXT NOT NULL,
            request_hash TEXT NOT NULL, status_code INTEGER NOT NULL, response_json TEXT NOT NULL,
            PRIMARY KEY (user_id, idem_key));
        """,
    ),
    (
        6,
        "ai_evaluation_governance",
        """
        CREATE TABLE eval_runs (
            run_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            dataset_id TEXT NOT NULL, dataset_version TEXT NOT NULL, dataset_digest TEXT NOT NULL,
            split TEXT NOT NULL,
            provider_kind TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL, label TEXT NOT NULL,
            overall TEXT NOT NULL,
            gates_passed INTEGER NOT NULL, gates_failed INTEGER NOT NULL, gates_not_evaluated INTEGER NOT NULL,
            metrics_digest TEXT NOT NULL, report_sha256 TEXT NOT NULL, report_json TEXT NOT NULL);
        CREATE INDEX idx_eval_runs_created ON eval_runs(created_at);
        CREATE TABLE eval_exceptions (
            exception_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES eval_runs(run_id),
            metric_key TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('pending', 'accepted', 'rejected')),
            justification TEXT NOT NULL,
            raised_by TEXT NOT NULL, raised_at TEXT NOT NULL,
            decided_by TEXT, decided_at TEXT, decision_reason TEXT);
        CREATE TABLE model_change_requests (
            request_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL, requested_by TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('model', 'prompt', 'provider')),
            subject_id TEXT NOT NULL, from_version TEXT NOT NULL, to_version TEXT NOT NULL,
            run_id TEXT NOT NULL REFERENCES eval_runs(run_id),
            rationale TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('requested', 'approved', 'rejected')),
            decided_by TEXT, decided_at TEXT, decision_reason TEXT,
            accepted_exceptions INTEGER NOT NULL DEFAULT 0);
        """,
    ),
]


def migrate(db: Database, migrations: list[tuple[int, str, str]] | None = None) -> list[int]:
    """Apply pending migrations, each in its own transaction. Returns versions applied."""
    migrations = MIGRATIONS if migrations is None else migrations
    versions = [m[0] for m in migrations]
    if versions != list(range(1, len(versions) + 1)):
        raise MigrationError("migration versions must be contiguous starting at 1")
    db.conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, name TEXT NOT NULL)"
    )
    applied = {r["version"]: r["name"] for r in db.conn.execute("SELECT * FROM schema_migrations")}
    for v, name, _ in migrations:
        if v in applied and applied[v] != name:
            raise MigrationError(f"migration {v} was applied as {applied[v]!r}, now {name!r}")
    done: list[int] = []
    for v, name, sql in migrations:
        if v in applied:
            continue
        try:
            with db.transaction() as conn:
                for stmt in _split(sql):
                    conn.execute(stmt)
                conn.execute("INSERT INTO schema_migrations VALUES (?, ?)", (v, name))
        except Exception as exc:
            raise MigrationError(f"migration {v} ({name}) failed: {exc}") from exc
        done.append(v)
    return done


def _split(sql: str) -> list[str]:
    """Split on ';' outside CREATE TRIGGER ... END blocks."""
    out, buf, in_trigger = [], [], False
    for line in sql.splitlines():
        buf.append(line)
        up = line.strip().upper()
        if up.startswith("CREATE TRIGGER"):
            in_trigger = True
        if in_trigger:
            if up.endswith("END;"):
                out.append("\n".join(buf))
                buf, in_trigger = [], False
        elif line.rstrip().endswith(";"):
            out.append("\n".join(buf))
            buf = []
    if "".join(buf).strip():
        out.append("\n".join(buf))
    return [s.strip().rstrip(";") for s in out if s.strip()]
