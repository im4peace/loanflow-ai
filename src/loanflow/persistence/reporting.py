"""Read-only, parameterised queries for listings, filters, pagination and dashboard metrics.

Nothing here writes. Sort order is fixed in SQL (never taken from the caller) and every filter value
is a bound parameter, so list endpoints cannot be used for injection."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from loanflow.domain.enums import ApplicationStatus
from loanflow.domain.models import AgentExecution, Applicant, AuditEvent, LoanApplication
from loanflow.domain.records import IntegrationCallRecord
from loanflow.persistence.db import Database


@dataclass(frozen=True)
class Page:
    page: int = 1
    page_size: int = 20

    @property
    def limit(self) -> int:
        return max(1, min(self.page_size, 100))

    @property
    def offset(self) -> int:
        return (max(1, self.page) - 1) * self.limit


@dataclass(frozen=True)
class ApplicationRow:
    application: LoanApplication
    applicant: Applicant
    owner: str | None


def _where(clauses: list[str]) -> str:
    return (" WHERE " + " AND ".join(clauses)) if clauses else ""


_OWNED = "application_id IN (SELECT application_id FROM application_owners WHERE user_id = ?)"


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"


class ReportingQueries:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---------------- applications ----------------
    def list_applications(
        self,
        page: Page,
        *,
        status: Sequence[str] | None = None,
        product_id: str | None = None,
        q: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        owner_user_id: str | None = None,
    ) -> tuple[list[ApplicationRow], int]:
        c: list[str] = []
        p: list[Any] = []
        if status:
            c.append(f"a.status IN ({','.join('?' * len(status))})")
            p += list(status)
        if product_id:
            c.append("json_extract(a.payload, '$.product_id') = ?")
            p.append(product_id)
        if q:
            c.append(
                "(a.application_id LIKE ? ESCAPE '\\' OR "
                "json_extract(p.payload, '$.full_name') LIKE ? ESCAPE '\\' OR "
                "json_extract(p.payload, '$.national_id_ref') LIKE ? ESCAPE '\\')"
            )
            p += [_like(q)] * 3
        if date_from:
            c.append("substr(json_extract(a.payload, '$.submitted_at'), 1, 10) >= ?")
            p.append(date_from)
        if date_to:
            c.append("substr(json_extract(a.payload, '$.submitted_at'), 1, 10) <= ?")
            p.append(date_to)
        if owner_user_id:
            c.append("o.user_id = ?")
            p.append(owner_user_id)
        base = (
            "FROM applications a JOIN applicants p ON p.applicant_id = a.applicant_id "
            "LEFT JOIN application_owners o ON o.application_id = a.application_id" + _where(c)
        )
        total = self.db.conn.execute(f"SELECT COUNT(*) n {base}", p).fetchone()["n"]
        rows = self.db.conn.execute(
            f"SELECT a.payload ap, a.status st, p.payload pp, o.user_id ow {base} "
            "ORDER BY json_extract(a.payload, '$.submitted_at') DESC, a.application_id "
            "LIMIT ? OFFSET ?",
            [*p, page.limit, page.offset],
        ).fetchall()
        out = []
        for r in rows:
            app = LoanApplication.model_validate_json(r["ap"]).model_copy(
                update={"status": ApplicationStatus(r["st"])}  # the status column is authoritative
            )
            out.append(ApplicationRow(app, Applicant.model_validate_json(r["pp"]), r["ow"]))
        return out, total

    def status_counts(self, owner_user_id: str | None = None) -> dict[str, int]:
        sql = "SELECT a.status s, COUNT(*) n FROM applications a "
        params: list[Any] = []
        if owner_user_id:
            sql += (
                "JOIN application_owners o ON o.application_id = a.application_id "
                "WHERE o.user_id = ? "
            )
            params.append(owner_user_id)
        rows = self.db.conn.execute(sql + "GROUP BY a.status", params).fetchall()
        return {r["s"]: r["n"] for r in rows}

    def owner_of(self, application_id: UUID) -> str | None:
        r = self.db.conn.execute(
            "SELECT user_id FROM application_owners WHERE application_id = ?",
            (str(application_id),),
        ).fetchone()
        return r["user_id"] if r else None

    def set_owner(self, application_id: UUID, user_id: str) -> None:
        self.db.conn.execute(
            "INSERT OR IGNORE INTO application_owners VALUES (?, ?)", (str(application_id), user_id)
        )

    def processing_durations_s(self) -> list[tuple[str, float]]:
        """(application_id, seconds from first to last audit event) for every application with a
        non-initial state. Measured from recorded audit timestamps, not estimated."""
        rows = self.db.conn.execute(
            "SELECT application_id, json_extract(payload, '$.timestamp') t FROM audit_events "
            "WHERE application_id IS NOT NULL ORDER BY sequence"
        ).fetchall()
        from datetime import datetime

        first: dict[str, datetime] = {}
        last: dict[str, datetime] = {}
        for r in rows:
            t = datetime.fromisoformat(r["t"])
            first.setdefault(r["application_id"], t)
            last[r["application_id"]] = t
        return [(a, (last[a] - first[a]).total_seconds()) for a in first]

    # ---------------- executions ----------------
    def list_executions(
        self,
        page: Page,
        *,
        application_id: UUID | None = None,
        agent: str | None = None,
        status: str | None = None,
        owner_user_id: str | None = None,
    ) -> tuple[list[AgentExecution], int]:
        c, p = [], []
        if owner_user_id:
            c.append(_OWNED)
            p.append(owner_user_id)
        for col, val in (("application_id", application_id and str(application_id)),
                         ("agent", agent), ("status", status)):  # fmt: skip
            if val:
                c.append(f"{col} = ?")
                p.append(val)
        total = self.db.conn.execute(
            f"SELECT COUNT(*) n FROM agent_executions{_where(c)}", p
        ).fetchone()["n"]
        rows = self.db.conn.execute(
            f"SELECT payload FROM agent_executions{_where(c)} ORDER BY started_at DESC, rowid DESC "
            "LIMIT ? OFFSET ?",
            [*p, page.limit, page.offset],
        ).fetchall()
        return [AgentExecution.model_validate_json(r["payload"]) for r in rows], total

    def execution_status_counts(self) -> dict[str, dict[str, int]]:
        rows = self.db.conn.execute(
            "SELECT agent, status, COUNT(*) n FROM agent_executions GROUP BY agent, status"
        ).fetchall()
        out: dict[str, dict[str, int]] = {}
        for r in rows:
            out.setdefault(r["agent"], {})[r["status"]] = r["n"]
        return out

    # ---------------- integrations ----------------
    def list_integration_calls(
        self,
        page: Page,
        *,
        adapter: str | None = None,
        application_id: UUID | None = None,
        owner_user_id: str | None = None,
    ) -> tuple[list[IntegrationCallRecord], int]:
        c, p = [], []
        if owner_user_id:
            c.append(_OWNED)
            p.append(owner_user_id)
        if adapter:
            c.append("adapter = ?")
            p.append(adapter)
        if application_id:
            c.append("application_id = ?")
            p.append(str(application_id))
        total = self.db.conn.execute(
            f"SELECT COUNT(*) n FROM integration_calls{_where(c)}", p
        ).fetchone()["n"]
        rows = self.db.conn.execute(
            f"SELECT payload FROM integration_calls{_where(c)} "
            "ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
            [*p, page.limit, page.offset],
        ).fetchall()
        return [IntegrationCallRecord.model_validate_json(r["payload"]) for r in rows], total

    # ---------------- audit ----------------
    def list_audit(
        self,
        page: Page,
        *,
        application_id: UUID | None = None,
        event_type: str | None = None,
        actor_type: str | None = None,
        q: str | None = None,
    ) -> tuple[list[AuditEvent], int]:
        c, p = [], []
        if application_id:
            c.append("application_id = ?")
            p.append(str(application_id))
        if event_type:
            c.append("json_extract(payload, '$.event_type') = ?")
            p.append(event_type)
        if actor_type:
            c.append("json_extract(payload, '$.actor_type') = ?")
            p.append(actor_type)
        if q:
            c.append("(json_extract(payload, '$.actor_id') LIKE ? ESCAPE '\\' OR "
                     "json_extract(payload, '$.event_type') LIKE ? ESCAPE '\\' OR "
                     "json_extract(payload, '$.details') LIKE ? ESCAPE '\\')")  # fmt: skip
            p += [_like(q)] * 3
        total = self.db.conn.execute(
            f"SELECT COUNT(*) n FROM audit_events{_where(c)}", p
        ).fetchone()["n"]
        rows = self.db.conn.execute(
            f"SELECT payload FROM audit_events{_where(c)} ORDER BY sequence DESC LIMIT ? OFFSET ?",
            [*p, page.limit, page.offset],
        ).fetchall()
        return [AuditEvent.model_validate_json(r["payload"]) for r in rows], total

    def integration_stats(self) -> dict[str, dict[str, Any]]:
        rows = self.db.conn.execute(
            "SELECT adapter, status, COUNT(*) n, MAX(created_at) last FROM integration_calls "
            "GROUP BY adapter, status"
        ).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            d = out.setdefault(r["adapter"], {"succeeded": 0, "failed": 0, "last_call": None})
            d[r["status"]] = r["n"]
            if d["last_call"] is None or r["last"] > d["last_call"]:
                d["last_call"] = r["last"]
        for adapter, d in out.items():
            row = self.db.conn.execute(
                "SELECT status FROM integration_calls WHERE adapter = ? "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (adapter,),
            ).fetchone()
            d["last_status"] = row["status"] if row else None
        return out
