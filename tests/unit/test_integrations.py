import threading
import time
from datetime import date, datetime
from decimal import Decimal

import pytest

from loanflow.integrations.base import SimulationConfig
from loanflow.integrations.breaker import CircuitBreaker
from loanflow.integrations.bureau import (
    BureauObligation,
    BureauProfile,
    BureauRequest,
    BureauResponse,
    CreditBureauAdapter,
)
from loanflow.integrations.errors import CircuitOpenError, IntegrationConfigError
from loanflow.integrations.gateway import IntegrationGateway
from loanflow.integrations.identity import IdentityRequest, IdentityVerificationAdapter
from loanflow.integrations.income import IncomeVerificationAdapter, IncomeVerificationRequest
from loanflow.integrations.screening import ScreeningAdapter, ScreeningRequest
from loanflow.integrations.suite import build_suite
from loanflow.timeutil import DUBAI_TZ
from loanflow.workflow.audit import AuditLogger

REF = "SYN-000123"
FIXED = datetime(2026, 1, 15, 10, 0, tzinfo=DUBAI_TZ)
clock = lambda: FIXED  # noqa: E731


def cfg(scenario):
    return SimulationConfig(default=scenario)


def idreq(cid="c1", ref=REF):
    return IdentityRequest(correlation_id=cid, applicant_ref=ref, full_name="Alpha Testcase",
                           date_of_birth=date(1990, 1, 1), nationality="Synthlandian")  # fmt: skip


def screq(cid="c1"):
    return ScreeningRequest(correlation_id=cid, applicant_ref=REF, full_name="Alpha Testcase",
                            date_of_birth=date(1990, 1, 1), nationality="Synthlandian")  # fmt: skip


def mk(cls, scenario=None, **kw):
    kw.setdefault("timeout_s", 0.05)
    kw.setdefault("clock", clock)
    return cls(cfg(scenario) if scenario else None, **kw)


# ---------- identity ----------
@pytest.mark.parametrize("scenario,status", [
    ("identity_verified", "verified"), ("identity_mismatch", "mismatch"),
    ("expired_identity", "expired"), ("missing_information", "missing_information"),
])  # fmt: skip
def test_identity_scenarios(scenario, status):
    inv = mk(IdentityVerificationAdapter, scenario).invoke(idreq())
    assert inv.ok and inv.response.status == status and inv.attempts == 1
    assert inv.response.service == "SIMULATED_IDENTITY_SERVICE" and inv.scenario == scenario
    assert inv.started_at.tzinfo and inv.finished_at >= inv.started_at


def test_expired_identity_has_past_expiry_and_verified_future():
    exp = mk(IdentityVerificationAdapter, "expired_identity").invoke(idreq()).response
    ok = mk(IdentityVerificationAdapter, "identity_verified").invoke(idreq()).response
    assert exp.identity_expiry < FIXED.date() < ok.identity_expiry


def test_responses_are_deterministic_and_correlation_independent():
    a = mk(IdentityVerificationAdapter).invoke(idreq("c1")).response
    b = mk(IdentityVerificationAdapter).invoke(idreq("c2")).response
    assert a == b and a.verification_reference.startswith("SYN-IDV-")
    assert (
        a.verification_reference
        != mk(IdentityVerificationAdapter)
        .invoke(idreq(ref="SYN-000124"))
        .response.verification_reference
    )


def test_service_unavailable_is_retried_then_reported():
    inv = mk(IdentityVerificationAdapter, "service_unavailable", max_retries=2).invoke(idreq())
    assert not inv.ok and inv.attempts == 3 and inv.retryable
    assert inv.error_class == "IntegrationUnavailableError"


def test_timeout_is_enforced_and_retried():
    inv = mk(IdentityVerificationAdapter, "timeout", max_retries=1).invoke(idreq())
    assert not inv.ok and inv.error_class == "IntegrationTimeoutError" and inv.attempts == 2
    assert inv.retryable


def test_invalid_response_is_not_retried_and_not_echoed():
    inv = mk(IdentityVerificationAdapter, "invalid_response", max_retries=3).invoke(idreq())
    assert not inv.ok and inv.attempts == 1 and not inv.retryable
    assert inv.error_class == "IntegrationInvalidResponseError"
    assert "probably_fine" not in inv.model_dump_json()


def test_backoff_uses_injected_sleep():
    slept = []
    a = mk(
        IdentityVerificationAdapter,
        "service_unavailable",
        max_retries=2,
        backoff_s=0.5,
        sleep=slept.append,
    )
    a.invoke(idreq())
    assert slept == [0.5, 1.0]


def test_unknown_scenario_and_bad_settings_rejected():
    with pytest.raises(IntegrationConfigError):
        IdentityVerificationAdapter(SimulationConfig(default="chaos"))
    with pytest.raises(IntegrationConfigError):
        IdentityVerificationAdapter(SimulationConfig(overrides={REF: "chaos"}))
    with pytest.raises(IntegrationConfigError):
        IdentityVerificationAdapter(timeout_s=0)


def test_per_subject_overrides():
    a = IdentityVerificationAdapter(
        SimulationConfig(overrides={REF: "identity_mismatch"}), timeout_s=0.05, clock=clock
    )
    assert a.invoke(idreq()).response.status == "mismatch"
    assert a.invoke(idreq(ref="SYN-999999")).response.status == "verified"


def test_requests_reject_real_looking_identifiers():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        idreq(ref="784-0000-0000000-0")


# ---------- screening ----------
@pytest.mark.parametrize("scenario,status", [
    ("clear", "clear"), ("potential_match", "potential_match"),
    ("confirmed_block", "confirmed_block"), ("insufficient_information", "insufficient_information"),
])  # fmt: skip
def test_screening_scenarios(scenario, status):
    r = mk(ScreeningAdapter, scenario).invoke(screq()).response
    assert r.status == status and r.list_version == "SYNTHETIC-LIST-DEMO"
    assert (r.match_reference is not None) == (status in {"potential_match", "confirmed_block"})


@pytest.mark.parametrize("scenario,err", [("screening_unavailable", "IntegrationUnavailableError"),
                                          ("timeout", "IntegrationTimeoutError"),
                                          ("invalid_response", "IntegrationInvalidResponseError")])  # fmt: skip
def test_screening_failures(scenario, err):
    inv = mk(ScreeningAdapter, scenario, max_retries=0).invoke(screq())
    assert not inv.ok and inv.error_class == err


# ---------- bureau ----------
def breq():
    return BureauRequest(correlation_id="c", applicant_ref=REF)


def test_bureau_standard_is_consistent_and_labelled_synthetic():
    r = mk(CreditBureauAdapter).invoke(breq()).response
    assert r.consistency_issues() == [] and r.credit_score == 720
    assert r.total_monthly_repayment == Decimal("1000.00") and r.bureau_reference.startswith(
        "SYN-BUR-"
    )
    assert "not an official AECB API" in r.disclaimer and "not a real scoring model" in r.disclaimer
    assert r.generated_at == FIXED and r.enquiries_6m == 1 and len(r.obligations) == 1


def test_bureau_profile_playback():
    p = BureauProfile(credit_score=810, obligations=(
        BureauObligation(product_type="card", outstanding_balance=Decimal("5000"), monthly_repayment=Decimal("250")),),
        enquiries_6m=4)  # fmt: skip
    r = CreditBureauAdapter(profiles={REF: p}, timeout_s=0.05, clock=clock).invoke(breq()).response
    assert (
        r.credit_score == 810
        and r.total_monthly_repayment == Decimal("250.00")
        and r.enquiries_6m == 4
    )


def test_bureau_delinquent_and_inconsistent():
    d = mk(CreditBureauAdapter, "delinquent").invoke(breq()).response
    assert d.credit_score == 540 and d.missed_payments_12m == 3 and d.max_days_past_due == 90
    assert d.consistency_issues() == []
    bad = mk(CreditBureauAdapter, "inconsistent_data").invoke(breq()).response
    assert set(bad.consistency_issues()) == {
        "TOTAL_REPAYMENT_MISMATCH",
        "DELINQUENCY_WITHOUT_MISSED_PAYMENTS",
    }


def test_bureau_contradiction_the_other_way():
    r = mk(CreditBureauAdapter).invoke(breq()).response
    r2 = BureauResponse.model_validate({**r.model_dump(mode="json"), "missed_payments_12m": 2})
    assert r2.consistency_issues() == ["MISSED_PAYMENTS_WITHOUT_DELINQUENCY"]


@pytest.mark.parametrize("scenario", ["service_unavailable", "timeout", "invalid_response"])
def test_bureau_failures(scenario):
    assert not mk(CreditBureauAdapter, scenario, max_retries=0).invoke(breq()).ok


# ---------- income ----------
def ireq(amount="20000.00"):
    return IncomeVerificationRequest(correlation_id="c", applicant_ref=REF, employer_name="Demo Holdings LLC",
                                     declared_monthly_income=Decimal(amount))  # fmt: skip


def test_income_scenarios():
    ok = mk(IncomeVerificationAdapter, "income_verified").invoke(ireq()).response
    assert (
        ok.status == "verified"
        and ok.verified_monthly_income == Decimal("20000.00")
        and ok.employment_months == 48
    )
    mm = mk(IncomeVerificationAdapter, "income_mismatch").invoke(ireq()).response
    assert mm.status == "mismatch" and mm.verified_monthly_income == Decimal("12000.00")
    un = mk(IncomeVerificationAdapter, "employer_unverified").invoke(ireq()).response
    assert un.employer_status == "unverified" and un.verified_monthly_income is None
    ms = mk(IncomeVerificationAdapter, "missing_information").invoke(ireq()).response
    assert ms.status == "missing_information" and ms.employer_status == "not_found"


@pytest.mark.parametrize("scenario", ["timeout", "service_unavailable", "invalid_response"])
def test_income_failures(scenario):
    assert not mk(IncomeVerificationAdapter, scenario, max_retries=0).invoke(ireq()).ok


# ---------- circuit breaker ----------
def test_breaker_state_machine():
    t = [0.0]
    b = CircuitBreaker(failure_threshold=2, reset_after_s=10, clock=lambda: t[0])
    assert b.state == "closed"
    b.record_failure()
    b.before_call()
    b.record_failure()
    assert b.state == "open"
    with pytest.raises(CircuitOpenError):
        b.before_call()
    t[0] = 10
    assert b.state == "half_open"
    b.before_call()  # the single trial
    with pytest.raises(CircuitOpenError):
        b.before_call()  # second concurrent trial refused
    b.record_failure()  # trial failed: reopen immediately
    assert b.state == "open"
    t[0] = 25
    b.before_call()
    b.record_success()
    assert b.state == "closed"


def test_breaker_validation():
    with pytest.raises(ValueError):
        CircuitBreaker(failure_threshold=0)


def test_adapter_opens_circuit_and_stops_calling_the_service():
    calls = []
    a = mk(IdentityVerificationAdapter, "service_unavailable", max_retries=0,
           breaker=CircuitBreaker(failure_threshold=2, reset_after_s=60))  # fmt: skip
    orig = a._simulate
    a._simulate = lambda r, s: (calls.append(1), orig(r, s))[1]
    a.invoke(idreq())
    a.invoke(idreq())
    third = a.invoke(idreq())
    assert third.error_class == "CircuitOpenError" and third.attempts == 0 and not third.retryable
    assert len(calls) == 2  # the service was not contacted while the circuit was open


def test_adapter_circuit_recovers_after_reset():
    t = [0.0]
    a = mk(
        IdentityVerificationAdapter, max_retries=0, breaker=CircuitBreaker(1, 5, clock=lambda: t[0])
    )
    a.config = cfg("service_unavailable")
    assert not a.invoke(idreq()).ok
    assert a.invoke(idreq()).error_class == "CircuitOpenError"
    a.config = cfg("identity_verified")
    t[0] = 6
    assert a.invoke(idreq()).ok and a.breaker.state == "closed"


# ---------- gateway ----------
@pytest.fixture
def gw(repos, clean_case):
    repos.applicants.add(clean_case.applicant)
    repos.applications.add(clean_case.application)
    return (
        IntegrationGateway(repos, AuditLogger(repos.audit), clock),
        clean_case.application.application_id,
        repos,
    )


def test_gateway_records_and_audits_without_sensitive_data(gw):
    g, aid, repos = gw
    out = g.call(mk(IdentityVerificationAdapter), idreq(), aid)
    assert (
        out.ok
        and not out.from_cache
        and out.provenance == f"integration:identity_verification:{out.call_id}"
    )
    ev = repos.audit.list(aid)[-1]
    blob = ev.model_dump_json()
    assert ev.details["resp_status"] == "verified" and ev.details["simulated"] is True
    assert "Alpha" not in blob and REF not in blob and "SYN-IDV" not in blob and "1990" not in blob
    rec = repos.integrations.list_for_application(aid)[0]
    assert "Alpha" not in rec.model_dump_json()  # no request payload is stored


def test_duplicate_request_is_served_from_cache_not_the_service(gw):
    g, aid, repos = gw
    a = mk(IdentityVerificationAdapter)
    calls = []
    orig = a._simulate
    a._simulate = lambda r, s: (calls.append(1), orig(r, s))[1]
    first = g.call(a, idreq("corr-A"), aid)
    second = g.call(a, idreq("corr-B"), aid)  # different correlation id, same request
    assert (
        second.from_cache and second.call_id == first.call_id and second.response == first.response
    )
    assert len(calls) == 1 and len(repos.integrations.list_for_application(aid)) == 1


def test_different_request_is_a_new_call(gw):
    g, aid, _ = gw
    a = mk(IdentityVerificationAdapter)
    g.call(a, idreq(), aid)
    other = IdentityRequest(correlation_id="c", applicant_ref=REF, full_name="Different Name",
                            date_of_birth=date(1990, 1, 1), nationality="Synthlandian")  # fmt: skip
    assert not g.call(a, other, aid).from_cache


def test_failed_calls_are_recorded_but_do_not_block_retry(gw):
    g, aid, repos = gw
    bad = g.call(
        mk(IdentityVerificationAdapter, "service_unavailable", max_retries=1), idreq(), aid
    )
    assert not bad.ok and bad.attempts == 2 and bad.error_class == "IntegrationUnavailableError"
    good = g.call(mk(IdentityVerificationAdapter), idreq(), aid)
    assert good.ok and not good.from_cache
    assert [r.status for r in repos.integrations.list_for_application(aid)] == [
        "failed",
        "succeeded",
    ]


def test_call_many_runs_in_parallel_and_persists_in_order(gw):
    g, aid, repos = gw
    ad = [mk(IdentityVerificationAdapter, timeout_s=2), mk(ScreeningAdapter, timeout_s=2),
          mk(CreditBureauAdapter, timeout_s=2)]  # fmt: skip
    threads = set()
    for a in ad:
        orig = a._simulate

        def slow(r, s, orig=orig):
            threads.add(threading.get_ident())
            time.sleep(0.25)
            return orig(r, s)

        a._simulate = slow
    t0 = time.perf_counter()
    outs = g.call_many([(ad[0], idreq()), (ad[1], screq()), (ad[2], breq())], aid)
    elapsed = time.perf_counter() - t0
    assert [o.adapter for o in outs] == [
        "identity_verification",
        "sanctions_screening",
        "credit_bureau",
    ]
    assert all(o.ok for o in outs) and elapsed < 0.65 and len(threads) == 3
    assert [r.adapter for r in repos.integrations.list_for_application(aid)] == [
        o.adapter for o in outs
    ]
    again = g.call_many([(ad[0], idreq()), (ad[1], screq())], aid)
    assert all(o.from_cache for o in again)


def test_gateway_lost_race_reuses_the_winner(gw, monkeypatch):
    g, aid, repos = gw
    a = mk(IdentityVerificationAdapter)
    inv = a.invoke(idreq())
    winner = g.record(a, idreq(), aid, inv)
    again = g.record(a, idreq(), aid, inv)  # identical success arrives second
    assert again.from_cache and again.call_id == winner.call_id


# ---------- suite / mode ----------
def test_suite_defaults_to_simulation_only():
    s = build_suite()
    assert all(a.simulated for a in (s.identity, s.screening, s.bureau, s.income))
    with pytest.raises(IntegrationConfigError, match="No live"):
        build_suite(mode="live")
