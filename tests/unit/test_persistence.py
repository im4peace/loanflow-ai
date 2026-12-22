from datetime import datetime
from uuid import uuid4

import pytest

from loanflow.domain.enums import (
    AgentName,
    ApplicationStatus,
    DecisionOutcome,
    ExecutionStatus,
    RecommendationOutcome,
)
from loanflow.domain.models import (
    AgentExecution,
    ApprovalDecision,
    UnderwritingRecommendation,
)
from loanflow.persistence.db import Database
from loanflow.persistence.errors import (
    ConcurrencyError,
    DuplicateRecordError,
    MigrationError,
    NotFoundError,
)
from loanflow.persistence.migrations import MIGRATIONS, migrate
from loanflow.timeutil import DUBAI_TZ

NOW = datetime(2026, 1, 15, 10, 0, tzinfo=DUBAI_TZ)


@pytest.fixture
def mem_db():
    db = Database()
    yield db
    db.close()


def seed(repos, case):
    repos.applicants.add(case.applicant)
    repos.applications.add(case.application)
    repos.case_data.put_credit_report(case.credit_report)
    repos.case_data.put_income_assessment(case.income_assessment)


def test_round_trip_all_entities(repos, clean_case):
    c = clean_case
    seed(repos, c)
    assert repos.applicants.get(c.applicant.applicant_id) == c.applicant
    app, version = repos.applications.get(c.application.application_id)
    assert app == c.application and version == 1
    assert repos.case_data.get_credit_report(c.applicant.applicant_id) == c.credit_report
    assert repos.case_data.get_income_assessment(c.applicant.applicant_id) == c.income_assessment
    assert repos.case_data.get_credit_report(uuid4()) is None
    assert repos.case_data.get_income_assessment(uuid4()) is None
    # money survives as exact Decimal
    assert (
        repos.applicants.get(c.applicant.applicant_id).gross_monthly_income
        == c.applicant.gross_monthly_income
    )


def test_assessment_upsert_and_injection_safe_kind(repos, clean_case):
    seed(repos, clean_case)
    aid = clean_case.application.application_id
    evil = "x'; DROP TABLE applications; --"
    repos.case_data.put_assessment(aid, evil, clean_case.credit_report)
    repos.case_data.put_assessment(aid, evil, clean_case.credit_report)  # upsert, no error
    assert repos.case_data.get_assessment(aid, evil, type(clean_case.credit_report)) is not None
    assert repos.case_data.get_assessment(aid, "other", type(clean_case.credit_report)) is None
    repos.applications.get(aid)  # table still exists


def test_duplicates_rejected(repos, clean_case):
    seed(repos, clean_case)
    with pytest.raises(DuplicateRecordError):
        repos.applicants.add(clean_case.applicant)
    with pytest.raises(DuplicateRecordError):
        repos.applications.add(clean_case.application)


def test_not_found(repos):
    with pytest.raises(NotFoundError):
        repos.applicants.get(uuid4())
    with pytest.raises(NotFoundError):
        repos.applications.get(uuid4())
    with pytest.raises(NotFoundError):
        repos.applications.update_status(uuid4(), ApplicationStatus.SUBMITTED, 1)


def test_foreign_key_violation_is_reported_as_constraint_error(repos, clean_case):
    with pytest.raises(DuplicateRecordError):  # FK violation surfaces as constraint error
        repos.applications.add(clean_case.application)


def test_optimistic_concurrency_on_status(repos, clean_case):
    seed(repos, clean_case)
    aid = clean_case.application.application_id
    v2 = repos.applications.update_status(aid, ApplicationStatus.SUBMITTED, 1)
    assert v2 == 2
    with pytest.raises(ConcurrencyError):
        repos.applications.update_status(aid, ApplicationStatus.VALIDATING, 1)  # stale
    app, v = repos.applications.get(aid)
    assert app.status is ApplicationStatus.SUBMITTED and v == 2
    assert [
        a.application_id for a in repos.applications.list_by_status(ApplicationStatus.SUBMITTED)
    ] == [aid]


def test_update_material_bumps_version(repos, clean_case):
    seed(repos, clean_case)
    changed = clean_case.application.model_copy(update={"tenor_months": 36})
    assert repos.applications.update_material(changed, 1) == 2
    assert repos.applications.get(changed.application_id)[0].tenor_months == 36
    with pytest.raises(ConcurrencyError):
        repos.applications.update_material(changed, 1)


def test_transaction_rollback_on_error(repos, clean_case):
    with pytest.raises(RuntimeError), repos.db.transaction():
        repos.applicants.add(clean_case.applicant)
        raise RuntimeError("boom")
    with pytest.raises(NotFoundError):
        repos.applicants.get(clean_case.applicant.applicant_id)


def test_nested_transaction_inner_failure_rolls_back_only_inner(repos, clean_case):
    with repos.db.transaction():
        repos.applicants.add(clean_case.applicant)
        with pytest.raises(RuntimeError), repos.db.transaction():
            repos.applications.add(clean_case.application)
            raise RuntimeError("inner")
    assert repos.applicants.get(clean_case.applicant.applicant_id)
    with pytest.raises(NotFoundError):
        repos.applications.get(clean_case.application.application_id)


def test_outer_rollback_discards_committed_inner(repos, clean_case):
    with pytest.raises(RuntimeError), repos.db.transaction():
        with repos.db.transaction():
            repos.applicants.add(clean_case.applicant)
        raise RuntimeError("outer")
    with pytest.raises(NotFoundError):
        repos.applicants.get(clean_case.applicant.applicant_id)


def rec(aid, **kw):
    d = dict(
        recommendation_id=uuid4(),
        application_id=aid,
        outcome=RecommendationOutcome.REFER_TO_HUMAN,
        debt_burden_ratio="0.4",
        rationale=["r"],
        policy_version="v",
        created_at=NOW,
    )
    d.update(kw)
    return UnderwritingRecommendation(**d)


def test_recommendation_versions_increment_and_latest(repos, clean_case):
    seed(repos, clean_case)
    aid = clean_case.application.application_id
    assert repos.recommendations.latest(aid) is None
    r1 = repos.recommendations.add(rec(aid))
    r2 = repos.recommendations.add(rec(aid))
    assert (r1.version, r2.version) == (1, 2)
    assert repos.recommendations.latest(aid) == r2
    assert repos.recommendations.get(r1.recommendation_id) == r1
    with pytest.raises(DuplicateRecordError):
        repos.recommendations.add(r1)
    with pytest.raises(NotFoundError):
        repos.recommendations.get(uuid4())


def test_approval_round_trip_and_one_decision_per_recommendation(repos, clean_case):
    seed(repos, clean_case)
    aid = clean_case.application.application_id
    r = repos.recommendations.add(rec(aid))
    d = ApprovalDecision(
        decision_id=uuid4(),
        application_id=aid,
        recommendation_id=r.recommendation_id,
        outcome=DecisionOutcome.APPROVED,
        decided_by="Layla Reviewer",
        reason="ok",
        decided_at=NOW,
    )
    repos.approvals.add(d)
    assert repos.approvals.for_application(aid) == [d]
    again = d.model_copy(update={"decision_id": uuid4()})
    with pytest.raises(DuplicateRecordError):
        repos.approvals.add(again)


def execution(aid, key="k", status=ExecutionStatus.RUNNING, **kw):
    d = dict(
        execution_id=uuid4(),
        application_id=aid,
        agent=AgentName.CREDIT_ASSESSMENT,
        status=status,
        started_at=NOW,
        idempotency_key=key,
    )
    d.update(kw)
    return AgentExecution(**d)


def test_execution_lifecycle_and_live_key_uniqueness(repos, clean_case):
    seed(repos, clean_case)
    aid = clean_case.application.application_id
    e = execution(aid)
    repos.executions.begin(e)
    assert repos.executions.find_running("k") == e
    with pytest.raises(DuplicateRecordError):
        repos.executions.begin(execution(aid))
    done = e.model_copy(update={"status": ExecutionStatus.SUCCEEDED, "finished_at": NOW})
    repos.executions.finish(done, '{"x":1}')
    assert repos.executions.find_succeeded("k") == (done, '{"x":1}')
    assert repos.executions.find_running("k") is None
    with pytest.raises(DuplicateRecordError):  # succeeded keys are still unique
        repos.executions.begin(execution(aid))
    assert repos.executions.list_for_application(aid) == [done]
    with pytest.raises(NotFoundError):
        repos.executions.finish(execution(aid, "z"), None)


def test_failed_execution_does_not_block_retry(repos, clean_case):
    seed(repos, clean_case)
    aid = clean_case.application.application_id
    e = execution(aid)
    repos.executions.begin(e)
    repos.executions.finish(
        e.model_copy(update={"status": ExecutionStatus.FAILED, "finished_at": NOW, "error": "x"}),
        None,
    )
    repos.executions.begin(execution(aid))  # allowed


def test_workflow_state_cas(repos, clean_case):
    seed(repos, clean_case)
    aid = clean_case.application.application_id
    assert repos.workflow.get(aid) is None
    assert repos.workflow.save(aid, {"a": 1}, None) == 1
    with pytest.raises(DuplicateRecordError):
        repos.workflow.save(aid, {"a": 1}, None)
    assert repos.workflow.save(aid, {"a": 2}, 1) == 2
    with pytest.raises(ConcurrencyError):
        repos.workflow.save(aid, {"a": 3}, 1)
    assert repos.workflow.get(aid) == ({"a": 2}, 2)


# ---- migrations ----
def test_migrations_idempotent_and_tracked(mem_db):
    db = mem_db
    assert migrate(db) == [m[0] for m in MIGRATIONS]
    assert migrate(db) == []
    names = [
        r["name"] for r in db.conn.execute("SELECT name FROM schema_migrations ORDER BY version")
    ]
    assert names == [m[1] for m in MIGRATIONS]


def test_migration_failure_rolls_back_and_reports(mem_db):
    db = mem_db
    bad = [
        (1, "ok", "CREATE TABLE t (a INTEGER);"),
        (2, "bad", "CREATE TABLE u (a INTEGER); SELECT nope FROM zzz;"),
    ]
    with pytest.raises(MigrationError):
        migrate(db, bad)
    tables = {r[0] for r in db.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "t" in tables and "u" not in tables
    assert [r[0] for r in db.conn.execute("SELECT version FROM schema_migrations")] == [1]


def test_migration_gap_and_rename_detected(mem_db):
    db = mem_db
    with pytest.raises(MigrationError):
        migrate(db, [(2, "x", "SELECT 1")])
    migrate(db, [(1, "a", "CREATE TABLE q (a INTEGER);")])
    with pytest.raises(MigrationError):
        migrate(db, [(1, "renamed", "CREATE TABLE q (a INTEGER);")])


def test_file_database_persists_across_connections(tmp_path, clean_case):
    from loanflow.persistence.container import Repositories

    path = tmp_path / "sub" / "t.db"
    r1 = Repositories.sqlite(Database(path))
    r1.applicants.add(clean_case.applicant)
    r1.db.close()
    r2 = Repositories.sqlite(Database(path))
    assert r2.applicants.get(clean_case.applicant.applicant_id) == clean_case.applicant
    r2.db.close()
