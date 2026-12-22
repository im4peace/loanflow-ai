import time
from datetime import timedelta
from uuid import uuid4

import pytest
from pydantic import BaseModel

from loanflow.agents.base import (
    AgentOutcome,
    BaseAgent,
    DuplicateExecutionError,
    RetryableAgentError,
)
from loanflow.agents.runner import AgentRunner
from loanflow.domain.enums import AgentName, AuditEventType, ExecutionStatus
from loanflow.llm.base import LLMError, LLMTimeoutError, TokenUsage
from loanflow.persistence.audit_verify import verify_chain
from loanflow.timeutil import now_dubai
from loanflow.workflow.audit import AuditLogger


class In(BaseModel):
    n: int
    secret_note: str = "PII-NAME-Alice"


class Out(BaseModel):
    doubled: int


class Probe(BaseAgent[In, Out]):
    name = AgentName.CREDIT_ASSESSMENT
    output_model = Out
    max_retries = 2
    timeout_s = 1.0

    def __init__(self, behaviour=None):
        self.calls = 0
        self.behaviour = behaviour or []

    def execute(self, inp):
        self.calls += 1
        if self.behaviour:
            step = self.behaviour.pop(0)
            if isinstance(step, BaseException):
                raise step
            if callable(step):
                step()
        return AgentOutcome(
            Out(doubled=inp.n * 2), model_id="mock-1", provider="mock",
            usage=TokenUsage(prompt_tokens=10, completion_tokens=5),
        )  # fmt: skip


@pytest.fixture
def ctx(repos, clean_case):
    repos.applicants.add(clean_case.applicant)
    repos.applications.add(clean_case.application)
    runner = AgentRunner(repos, AuditLogger(repos.audit))
    return runner, clean_case.application.application_id, repos


def test_success_records_full_execution(ctx):
    runner, aid, repos = ctx
    res = runner.run(Probe(), aid, "corr-1", In(n=21))
    e = res.execution
    assert res.ok and res.output.doubled == 42 and not res.deduplicated
    assert e.status is ExecutionStatus.SUCCEEDED and e.correlation_id == "corr-1"
    assert e.agent is AgentName.CREDIT_ASSESSMENT and e.application_id == aid
    assert e.retry_count == 0 and e.model_id == "mock-1" and e.llm_provider == "mock"
    assert (e.prompt_tokens, e.completion_tokens) == (10, 5)
    assert e.started_at.tzinfo and e.finished_at >= e.started_at and e.duration_ms >= 0
    assert e.evidence_refs == [f"application:{aid}"] and e.error is None
    assert repos.executions.list_for_application(aid) == [e]


def test_data_minimization_in_records_and_audit(ctx):
    runner, aid, repos = ctx
    runner.run(Probe(), aid, "c", In(n=1))
    blob = repos.executions.list_for_application(aid)[0].model_dump_json()
    blob += "".join(ev.model_dump_json() for ev in repos.audit.list(aid))
    assert "PII-NAME-Alice" not in blob


def test_audit_event_written_for_each_execution(ctx):
    runner, aid, repos = ctx
    runner.run(Probe(), aid, "c", In(n=1))
    ev = repos.audit.list(aid)[-1]
    assert ev.event_type is AuditEventType.AGENT_EXECUTED and ev.actor_id == "credit_assessment"
    assert ev.details["status"] == "succeeded" and ev.details["correlation_id"] == "c"
    assert verify_chain(repos.db).ok


def test_duplicate_execution_returns_cached_without_rerun(ctx):
    runner, aid, repos = ctx
    agent = Probe()
    first = runner.run(agent, aid, "c", In(n=5))
    second = runner.run(agent, aid, "c2", In(n=5))
    assert agent.calls == 1 and second.deduplicated and second.output == first.output
    assert second.execution.execution_id == first.execution.execution_id
    assert len(repos.executions.list_for_application(aid)) == 1


def test_different_input_is_a_new_execution(ctx):
    runner, aid, _ = ctx
    agent = Probe()
    runner.run(agent, aid, "c", In(n=5))
    runner.run(agent, aid, "c", In(n=6))
    assert agent.calls == 2


def test_concurrent_running_duplicate_is_blocked(ctx):
    runner, aid, repos = ctx
    agent = Probe()
    inp = In(n=7)
    key = f"{agent.name.value}:{aid}:{agent.input_fingerprint(inp)}"
    from loanflow.domain.models import AgentExecution

    repos.executions.begin(AgentExecution(
        execution_id=uuid4(), application_id=aid, agent=agent.name,
        status=ExecutionStatus.RUNNING, started_at=now_dubai(), idempotency_key=key))  # fmt: skip
    with pytest.raises(DuplicateExecutionError):
        runner.run(agent, aid, "c", inp)
    assert agent.calls == 0


def test_stale_running_execution_is_reaped_and_rerun(repos, clean_case):
    repos.applicants.add(clean_case.applicant)
    repos.applications.add(clean_case.application)
    aid = clean_case.application.application_id
    t = [now_dubai()]
    runner = AgentRunner(repos, AuditLogger(repos.audit), clock=lambda: t[0], stale_after_s=60)
    agent, inp = Probe(), In(n=3)
    from loanflow.domain.models import AgentExecution

    key = f"{agent.name.value}:{aid}:{agent.input_fingerprint(inp)}"
    repos.executions.begin(AgentExecution(
        execution_id=uuid4(), application_id=aid, agent=agent.name,
        status=ExecutionStatus.RUNNING, started_at=t[0], idempotency_key=key))  # fmt: skip
    t[0] += timedelta(seconds=120)
    assert runner.run(agent, aid, "c", inp).ok
    statuses = [e.status for e in repos.executions.list_for_application(aid)]
    assert ExecutionStatus.FAILED in statuses and ExecutionStatus.SUCCEEDED in statuses


def test_retry_then_success(ctx):
    runner, aid, _ = ctx
    agent = Probe([RetryableAgentError("blip"), LLMTimeoutError("t")])
    res = runner.run(agent, aid, "c", In(n=2))
    assert res.ok and res.execution.retry_count == 2 and agent.calls == 3


def test_retry_exhaustion_fails_safely(ctx):
    runner, aid, repos = ctx
    agent = Probe([RetryableAgentError("down")] * 5)
    res = runner.run(agent, aid, "c", In(n=2))
    assert not res.ok and res.output is None and agent.calls == 3
    e = res.execution
    assert (
        e.status is ExecutionStatus.FAILED and "retries exhausted" in e.error and e.retry_count == 2
    )
    assert repos.audit.list(aid)[-1].details["status"] == "failed"


def test_failed_execution_can_be_retried_later(ctx):
    runner, aid, _ = ctx
    agent = Probe([RetryableAgentError("x")] * 3)
    assert not runner.run(agent, aid, "c", In(n=2)).ok
    assert runner.run(agent, aid, "c", In(n=2)).ok  # not blocked by the failed record


def test_non_retryable_error_not_retried(ctx):
    runner, aid, _ = ctx
    agent = Probe([ValueError("bug")])
    res = runner.run(agent, aid, "c", In(n=1))
    assert agent.calls == 1 and res.execution.status is ExecutionStatus.FAILED
    assert "ValueError" in res.execution.error and "retries exhausted" not in res.execution.error


def test_non_retryable_llm_error_stops_immediately(ctx):
    runner, aid, _ = ctx
    agent = Probe([LLMError("rejected")])
    res = runner.run(agent, aid, "c", In(n=1))
    assert agent.calls == 1 and not res.ok


def test_timeout_is_recorded_and_retried(ctx):
    runner, aid, _ = ctx
    agent = Probe([lambda: time.sleep(0.4)] * 3)
    agent.timeout_s, agent.max_retries = 0.05, 1
    res = runner.run(agent, aid, "c", In(n=1))
    assert res.execution.status is ExecutionStatus.TIMED_OUT and not res.ok
    assert res.execution.retry_count == 1 and "timed out" in res.execution.error


def test_timeout_then_success_on_retry(ctx):
    runner, aid, _ = ctx
    agent = Probe([lambda: time.sleep(0.3)])
    agent.timeout_s, agent.max_retries = 0.05, 1
    res = runner.run(agent, aid, "c", In(n=4))
    assert res.ok and res.execution.retry_count == 1


def test_backoff_uses_injected_sleep(repos, clean_case):
    repos.applicants.add(clean_case.applicant)
    repos.applications.add(clean_case.application)
    slept = []
    runner = AgentRunner(repos, AuditLogger(repos.audit), sleep=slept.append, backoff_s=0.5)
    agent = Probe([RetryableAgentError("x")] * 2)
    runner.run(agent, clean_case.application.application_id, "c", In(n=1))
    assert slept == [0.5, 1.0]


def test_error_text_is_redacted(ctx):
    runner, aid, _ = ctx
    agent = Probe([RuntimeError("call failed api_key=SUPERSECRETVALUE")])
    res = runner.run(agent, aid, "c", In(n=1))
    assert "SUPERSECRETVALUE" not in res.execution.error


def test_agents_never_touch_db_contract(ctx):
    """execute() receives only a typed input; the base class exposes no repository handle."""
    assert not hasattr(Probe(), "repos")
