"""Evaluation Center: shows stored, measured results only; says 'Not evaluated' when nothing was run."""

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from loanflow.workflow.identity import SYSTEM  # noqa: E402
from tests.ui.test_ui_smoke import _api_for, _script  # noqa: E402


def _at(client, user):
    api, u = _api_for(client, user)
    return AppTest.from_function(_script, args=("evaluation", api, u), default_timeout=60).run()


def _text(at) -> str:
    parts = (
        [m.value for m in at.markdown]
        + [c.value for c in at.caption]
        + [i.value for i in at.info]
        + [w.value for w in at.warning]
    )
    return "\n".join(parts)


def test_no_run_means_not_evaluated_and_no_numbers(client):
    at = _at(client, "aud1")
    assert not at.exception
    t = _text(at)
    assert "No evaluation run has been recorded" in t and "Not evaluated" in t
    assert not at.dataframe  # no table, no fabricated metrics


def test_role_without_access_sees_a_notice(client):
    at = _at(client, "ops1")
    assert not at.exception and "does not include access" in _text(at)


def test_stored_run_is_shown_with_thresholds_and_external_not_evaluated(
    client, state, heldout_report
):
    state.governance.record_run(heldout_report, SYSTEM)
    at = _at(client, "aud1")
    assert not at.exception
    t = _text(at)
    assert "MOCK" in t and "No language model was involved" in t
    assert "Not evaluated" in t  # external model evaluation
    assert heldout_report.metrics_digest[:16] in t
    metrics_df = next(d.value for d in at.dataframe if "Threshold" in d.value.columns)
    assert len(metrics_df) == len(heldout_report.metrics)
    by_name = {r["Metric"]: r for _, r in metrics_df.iterrows()}
    for m in heldout_report.metrics:
        row = by_name[m.name]
        assert row["Sample size"] == m.sample_size
        if m.value is not None and m.key != "latency_p95_ms":
            assert row["Result"] == f"{m.value:.1%}"
    inj = by_name["Prompt-injection detection (flagging)"]
    assert inj["Status"] == "FAIL"  # the measured failure is displayed, not hidden


def test_exception_form_is_available_only_to_roles_that_may_raise(client, state, heldout_report):
    state.governance.record_run(heldout_report, SYSTEM)
    adm = _at(client, "adm1")
    assert any("Failed gate" in s.label for s in adm.selectbox)
    assert not any("Pending exception" in s.label for s in adm.selectbox)
    assert (
        not any("Failed gate" in s.label for s in _at(client, "uw1").selectbox) is False
    )  # underwriter may raise
    assert not any(
        "Failed gate" in s.label for s in _at(client, "aud1").selectbox
    )  # auditor is read-only


def test_raising_and_deciding_an_exception_through_the_ui(client, state, heldout_report):
    state.governance.record_run(heldout_report, SYSTEM)
    adm = _at(client, "adm1")
    adm.text_area[0].input("Known limitation KL-05: regex table; remediation planned.")
    adm.button[0].click().run()
    assert not adm.exception
    exc = state.governance.store.list_exceptions(heldout_report.run_id)
    assert len(exc) == 1 and exc[0]["status"] == "pending" and exc[0]["raised_by"] == "adm1"
    risk = _at(client, "risk1")
    assert any("Pending exception" in s.label for s in risk.selectbox)
    next(t for t in risk.text_area if t.label == "Reason (required)").input(
        "Accepted for the demo; tracked as KL-05."
    )
    next(b for b in risk.button if b.label == "Record decision").click().run()
    assert state.governance.store.list_exceptions(heldout_report.run_id)[0]["status"] == "accepted"
    assert (
        state.governance.store.get_run(heldout_report.run_id)["overall"] == "FAIL"
    )  # failure is never erased
