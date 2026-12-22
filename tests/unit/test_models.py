from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from loanflow.config import Settings
from loanflow.domain.enums import (
    ActorType,
    AgentName,
    AuditEventType,
    DecisionOutcome,
    EmploymentStatus,
    ExecutionStatus,
    LoanPurpose,
    RecommendationOutcome,
)
from loanflow.domain.models import (
    GENESIS_HASH,
    AgentExecution,
    Applicant,
    ApprovalDecision,
    AuditEvent,
    LoanApplication,
    UnderwritingRecommendation,
)
from loanflow.timeutil import DUBAI_TZ, now_dubai

NOW = datetime(2026, 1, 15, 10, 0, tzinfo=DUBAI_TZ)


def applicant(**kw):
    d = dict(
        applicant_id=uuid4(),
        full_name="Alpha Testcase",
        date_of_birth=date(1990, 1, 1),
        nationality="Synthlandian",
        national_id_ref="SYN-000001",
        employment_status=EmploymentStatus.SALARIED,
        gross_monthly_income=Decimal("10000.00"),
    )
    d.update(kw)
    return Applicant(**d)


def test_applicant_valid_and_synthetic():
    assert applicant().is_synthetic is True


@pytest.mark.parametrize(
    "kw",
    [
        {"national_id_ref": "784-1990-1234567-1"},
        {"national_id_ref": "SYN-12"},
        {"gross_monthly_income": Decimal("-1")},
        {"gross_monthly_income": Decimal("1.234")},
        {"full_name": ""},
        {"is_synthetic": False},
    ],
)
def test_applicant_invalid(kw):
    with pytest.raises(ValidationError):
        applicant(**kw)


def test_models_are_frozen_and_forbid_extras():
    a = applicant()
    with pytest.raises(ValidationError):
        a.full_name = "x"
    with pytest.raises(ValidationError):
        applicant(unexpected=1)


def test_application_requires_aware_datetime_and_positive_amount():
    base = dict(
        application_id=uuid4(),
        applicant_id=uuid4(),
        product_id="PL-STD",
        requested_amount=Decimal("1000"),
        tenor_months=12,
        purpose=LoanPurpose.PERSONAL,
    )
    LoanApplication(**base, submitted_at=NOW)
    with pytest.raises(ValidationError):
        LoanApplication(**base, submitted_at=datetime(2026, 1, 1))
    with pytest.raises(ValidationError):
        LoanApplication(**{**base, "requested_amount": Decimal("0")}, submitted_at=NOW)


def test_execution_consistency():
    base = dict(
        execution_id=uuid4(),
        application_id=uuid4(),
        agent=AgentName.CREDIT_ASSESSMENT,
        started_at=NOW,
    )
    AgentExecution(**base, status=ExecutionStatus.SUCCEEDED, finished_at=NOW)
    with pytest.raises(ValidationError):
        AgentExecution(**base, status=ExecutionStatus.FAILED)  # no error recorded
    with pytest.raises(ValidationError):
        AgentExecution(**base, status=ExecutionStatus.SUCCEEDED, finished_at=NOW - timedelta(1))
    with pytest.raises(ValidationError):
        AgentExecution(**base, status=ExecutionStatus.RUNNING, finished_at=NOW)


def rec(**kw):
    d = dict(
        recommendation_id=uuid4(),
        application_id=uuid4(),
        outcome=RecommendationOutcome.RECOMMEND_APPROVE,
        debt_burden_ratio=Decimal("0.3"),
        rationale=["within policy"],
        policy_version="v1",
        created_at=NOW,
    )
    d.update(kw)
    return UnderwritingRecommendation(**d)


def test_recommendation_always_requires_human():
    assert rec().requires_human_decision is True
    with pytest.raises(ValidationError):
        rec(requires_human_decision=False)
    with pytest.raises(ValidationError):
        rec(rationale=[])


def decision(**kw):
    d = dict(
        decision_id=uuid4(),
        application_id=uuid4(),
        recommendation_id=uuid4(),
        outcome=DecisionOutcome.APPROVED,
        decided_by="Layla Reviewer",
        reason="ok",
        decided_at=NOW,
    )
    d.update(kw)
    return ApprovalDecision(**d)


def test_decision_must_be_human():
    assert decision().decided_by_type == ActorType.HUMAN
    for who in ["underwriting", "System", "AI", "loan_orchestrator"]:
        with pytest.raises(ValidationError):
            decision(decided_by=who)
    with pytest.raises(ValidationError):
        decision(decided_by_type=ActorType.AGENT)
    with pytest.raises(ValidationError):
        decision(reason="")


def event(**kw):
    d = dict(
        event_id=uuid4(),
        application_id=uuid4(),
        timestamp=NOW,
        event_type=AuditEventType.APPLICATION_SUBMITTED,
        actor_type=ActorType.SYSTEM,
        actor_id="system",
        details={"k": "v"},
    )
    d.update(kw)
    return AuditEvent(**d)


def test_audit_event_hash_and_tamper_detection():
    e = event().sealed()
    assert e.prev_hash == GENESIS_HASH and len(e.event_hash) == 64 and e.verify()
    assert not e.model_copy(update={"actor_id": "mallory"}).verify()
    assert event().verify() is False  # unsealed


def test_audit_hash_is_deterministic():
    e = event()
    assert e.compute_hash() == e.model_copy().compute_hash()


def test_settings_defaults_and_env_override():
    assert Settings.from_env({}).llm_provider == "mock"
    s = Settings.from_env({"LOANFLOW_LLM_PROVIDER": "other", "LOANFLOW_DB_PATH": "x.db"})
    assert s.llm_provider == "other" and s.db_path == "x.db" and s.timezone == "Asia/Dubai"


def test_now_dubai_is_aware_utc_plus_4():
    n = now_dubai()
    assert n.utcoffset() == timedelta(hours=4) and n.tzinfo is not UTC
