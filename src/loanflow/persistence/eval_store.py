"""Persistence for evaluation runs, exceptions and model-change requests (not part of the audit chain).

Rows are inserted once and only their review fields are updated by the governance service; the
hash-chained audit log (append-only) records who did what. No row stores prompts, model output or
personal data: reports carry metrics, ids and counts.
"""

import json
from typing import Any

from loanflow.persistence.db import Database

_RUN_COLS = (
    "run_id, created_at, dataset_id, dataset_version, dataset_digest, split, provider_kind, "
    "provider, model, label, overall, gates_passed, gates_failed, gates_not_evaluated, "
    "metrics_digest, report_sha256, report_json"
)


class EvalStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---- runs
    def add_run(self, row: dict[str, Any]) -> None:
        cols = _RUN_COLS.split(", ")
        self.db.conn.execute(
            f"INSERT INTO eval_runs ({_RUN_COLS}) VALUES ({', '.join('?' * len(cols))})",
            [row[c] for c in cols],
        )

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        cols = _RUN_COLS.replace(", report_json", "")
        rows = self.db.conn.execute(
            f"SELECT {cols} FROM eval_runs ORDER BY created_at DESC, run_id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        r = self.db.conn.execute(
            f"SELECT {_RUN_COLS} FROM eval_runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if r is None:
            return None
        d = dict(r)
        d["report"] = json.loads(d.pop("report_json"))
        return d

    # ---- exceptions
    def add_exception(self, row: dict[str, Any]) -> None:
        self.db.conn.execute(
            "INSERT INTO eval_exceptions (exception_id, run_id, metric_key, status, justification, "
            "raised_by, raised_at) VALUES (?, ?, ?, 'pending', ?, ?, ?)",
            (row["exception_id"], row["run_id"], row["metric_key"], row["justification"],
             row["raised_by"], row["raised_at"]),
        )  # fmt: skip

    def get_exception(self, exception_id: str) -> dict[str, Any] | None:
        r = self.db.conn.execute(
            "SELECT * FROM eval_exceptions WHERE exception_id = ?", (exception_id,)
        ).fetchone()
        return dict(r) if r else None

    def list_exceptions(self, run_id: str | None = None) -> list[dict[str, Any]]:
        q, a = "SELECT * FROM eval_exceptions", ()
        if run_id:
            q, a = q + " WHERE run_id = ?", (run_id,)
        return [dict(r) for r in self.db.conn.execute(q + " ORDER BY raised_at, exception_id", a)]

    def decide_exception(
        self, exception_id: str, status: str, by: str, at: str, reason: str
    ) -> int:
        cur = self.db.conn.execute(
            "UPDATE eval_exceptions SET status = ?, decided_by = ?, decided_at = ?, "
            "decision_reason = ? WHERE exception_id = ? AND status = 'pending'",
            (status, by, at, reason, exception_id),
        )
        return cur.rowcount

    # ---- model change requests
    def add_change(self, row: dict[str, Any]) -> None:
        self.db.conn.execute(
            "INSERT INTO model_change_requests (request_id, created_at, requested_by, kind, subject_id, "
            "from_version, to_version, run_id, rationale, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'requested')",
            (row["request_id"], row["created_at"], row["requested_by"], row["kind"], row["subject_id"],
             row["from_version"], row["to_version"], row["run_id"], row["rationale"]),
        )  # fmt: skip

    def get_change(self, request_id: str) -> dict[str, Any] | None:
        r = self.db.conn.execute(
            "SELECT * FROM model_change_requests WHERE request_id = ?", (request_id,)
        ).fetchone()
        return dict(r) if r else None

    def list_changes(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.conn.execute(
            "SELECT * FROM model_change_requests ORDER BY created_at, request_id")]  # fmt: skip

    def decide_change(
        self, request_id: str, status: str, by: str, at: str, reason: str, exceptions: int
    ) -> int:
        cur = self.db.conn.execute(
            "UPDATE model_change_requests SET status = ?, decided_by = ?, decided_at = ?, "
            "decision_reason = ?, accepted_exceptions = ? WHERE request_id = ? AND status = 'requested'",
            (status, by, at, reason, exceptions, request_id),
        )
        return cur.rowcount
