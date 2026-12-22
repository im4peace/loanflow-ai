"""Real OS processes against ONE SQLite file: audit-chain integrity, duplicate prevention and
checkpoint verification under concurrency. Workers are spawned (not forked) so each has its own
interpreter and connection, as separate API workers would."""

import multiprocessing as mp
from pathlib import Path

import pytest

from loanflow.persistence.audit_checkpoint import (
    LocalFileCheckpointPublisher,
    publish_checkpoint,
    verify_against_checkpoints,
)
from loanflow.persistence.audit_verify import verify_chain
from loanflow.persistence.container import Repositories
from loanflow.persistence.db import Database

ROOT = Path(__file__).resolve().parents[2]
PROCS, PER_PROC = 4, 25


def _append_worker(db_path: str, tag: int, n: int) -> int:
    from datetime import datetime
    from uuid import uuid4

    from loanflow.domain.enums import ActorType, AuditEventType
    from loanflow.domain.models import AuditEvent
    from loanflow.timeutil import DUBAI_TZ

    repos = Repositories.sqlite(Database(db_path), run_migrations=False)
    for i in range(n):
        repos.audit.append(AuditEvent(
            event_id=uuid4(), application_id=None, timestamp=datetime(2026, 1, 15, tzinfo=DUBAI_TZ),
            event_type=AuditEventType.WORKFLOW_CHECKPOINT, actor_type=ActorType.SYSTEM,
            actor_id=f"worker-{tag}", details={"i": i}))  # fmt: skip
    repos.db.conn.close()
    return n


def _submit_worker(db_path: str, applicant_json: str, application_json: str) -> bool:
    from loanflow.domain.models import Applicant, LoanApplication
    from loanflow.orchestration.services import build_services
    from loanflow.policy.config import load_policy, load_products
    from loanflow.workflow.case_service import CaseFile

    policy = load_policy(ROOT / "config" / "policy.default.toml")
    products = load_products(ROOT / "config" / "products.default.toml")
    repos = Repositories.sqlite(Database(db_path), run_migrations=False)
    svc = build_services(policy, products, repos=repos)
    case = CaseFile(
        Applicant.model_validate_json(applicant_json),
        LoanApplication.model_validate_json(application_json),
    )
    res = svc.submissions.submit(case)
    repos.db.conn.close()
    return res.duplicate


@pytest.fixture
def pool():
    ctx = mp.get_context("spawn")
    with ctx.Pool(PROCS) as p:
        yield p


def test_concurrent_processes_keep_the_audit_chain_intact(tmp_path, pool):
    path = tmp_path / "shared.db"
    Repositories.sqlite(Database(path)).db.conn.close()  # migrate once, before any worker starts
    done = pool.starmap(_append_worker, [(str(path), t, PER_PROC) for t in range(PROCS)])
    assert sum(done) == PROCS * PER_PROC
    db = Database(path)
    v = verify_chain(db)
    assert v.ok and v.checked == PROCS * PER_PROC and v.head_sequence == PROCS * PER_PROC
    seqs = [r[0] for r in db.conn.execute("SELECT sequence FROM audit_events ORDER BY sequence")]
    assert seqs == list(range(1, PROCS * PER_PROC + 1))  # no gaps, no duplicates
    per_actor = db.conn.execute("SELECT COUNT(DISTINCT event_id) FROM audit_events").fetchone()[0]
    assert per_actor == PROCS * PER_PROC
    # a checkpoint taken after the concurrent run verifies, and truncation afterwards is caught
    pub = LocalFileCheckpointPublisher(tmp_path / "anchor", b"multiprocess-key-0123456")
    publish_checkpoint(db, pub)
    assert verify_against_checkpoints(db, pub).ok
    for (name,) in db.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger'"
    ).fetchall():
        db.conn.execute(f"DROP TRIGGER {name}")
    db.conn.execute("DELETE FROM audit_events WHERE sequence > 90")
    assert verify_against_checkpoints(db, pub).truncation_detected
    db.conn.close()


def test_concurrent_identical_submissions_create_exactly_one_application(tmp_path, pool):
    from loanflow.policy.config import load_products
    from loanflow.scenarios import ROOT as SROOT
    from loanflow.scenarios import _clean_case

    path = tmp_path / "shared.db"
    Repositories.sqlite(Database(path)).db.conn.close()
    case = _clean_case(load_products(SROOT / "config" / "products.default.toml"))
    args = (str(path), case.applicant.model_dump_json(), case.application.model_dump_json())
    results = pool.starmap(_submit_worker, [args] * PROCS)
    assert results.count(False) == 1 and results.count(True) == PROCS - 1
    db = Database(path)
    assert db.conn.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 1
    assert verify_chain(db).ok
    db.conn.close()
