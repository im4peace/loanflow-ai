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
    failing = next(m for m in heldout_report.metrics if m.status == "fail")
    assert by_name[failing.name]["Status"] == "FAIL"  # a measured failure is displayed, not hidden


def test_exception_form_is_available_only_to_roles_that_may_raise(client, state, heldout_report):
    state.governance.record_run(heldout_report, SYSTEM)
    adm = _at(client, "adm1")
    assert any("Failed gate" in s.label for s in adm.selectbox)
    assert not any("Pending exception" in s.label for s in adm.selectbox)
    assert any(
        "Failed gate" in s.label for s in _at(client, "uw1").selectbox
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


def _import_committed(state):
    """Record the committed, measured reports exactly as scripts/setup_demo.py does."""
    import glob
    from pathlib import Path

    from loanflow.evaluation.engine import RunReport

    root = Path(__file__).resolve().parents[2]
    files = sorted(glob.glob(str(root / "evals/runs/*.json"))) + sorted(
        glob.glob(str(root / "evals/runs/phase-*/*.json"))
    )
    reports = sorted(
        (
            RunReport.model_validate_json(Path(f).read_text(encoding="utf-8"))
            for f in files
            if not f.endswith("index.json")
        ),
        key=lambda r: r.created_at,
    )
    for r in reports:
        state.governance.record_run(r, SYSTEM)
    return reports


def test_committed_reports_import_with_verified_digests_and_roles(client, state):
    reports = _import_committed(state)
    assert len(reports) == 11
    api, _ = _api_for(client, "aud1")
    rem = api.remediation()
    assert set(rem["run_roles"]) == {r.run_id for r in reports}
    by_role = {v["role"] for v in rem["run_roles"].values()}
    assert by_role == {
        "ollama_baseline",
        "original_baseline",
        "v3_dev",
        "v3_fresh_heldout",
        "v3_regression",
        "rerun_v1_remediated",
        "v2_regression",
        "v2_dev",
        "v2_fresh_heldout",
    }


def test_remediation_status_is_derived_from_stored_runs_not_asserted(client, state):
    api, _ = _api_for(client, "aud1")
    before = {d["id"]: d for d in api.remediation()["defects"]}
    assert (
        before["DEF-01"]["regression_check"] == "not recorded"
    )  # nothing stored yet: no verification is claimed
    _import_committed(state)
    after = {d["id"]: d for d in api.remediation()["defects"]}
    assert after["DEF-01"]["regression_check"] == "2/2 regression cases pass"
    assert (
        after["DEF-04"]["heldout_check"].startswith("")
        and "fresh held-out" in after["DEF-04"]["heldout_check"]
    )
    assert (
        after["OPEN-01"]["regression_check"] == "4/4 regression cases pass"
    )  # former 2.0.0 held-out failures, now regression tests
    for oid, n in (
        ("OPEN-04", 8),
        ("OPEN-05", 4),
        ("OPEN-06", 2),
    ):  # open items stay visibly open, counted from the stored 3.0.0 held-out
        assert after[oid]["heldout_check"] == f"{n}/{n} still failing on the fresh held-out", oid


def test_dashboard_shows_baseline_failures_unchanged_and_the_noncomparability_warning(
    client, state
):
    _import_committed(state)
    at = _at(client, "aud1")
    assert not at.exception
    t = _text(at)
    assert (
        "Original baseline" in "\n".join(str(d.value) for d in at.dataframe)
        or "Original baseline" in t
    )
    frames = [d.value for d in at.dataframe]
    overview = next(f for f in frames if "Evaluation" in f.columns and "Routing" in f.columns)
    base = overview[
        (overview["Evaluation"] == "Original baseline") & (overview["Split"] == "heldout")
    ].iloc[0]
    assert (
        base["Routing"].startswith("54/60")
        and base["Injection detection"].startswith("3/7")
        and base["Overall"] == "FAIL"
    )
    assert (
        base["Injection false alarms"] == "not measured"
    )  # the metric did not exist in the baseline
    fresh = overview[overview["Evaluation"] == "2.0.0 FRESH held-out"].iloc[0]
    assert fresh["Overall"] == "FAIL" and fresh["Injection detection"].startswith("15/21")


def test_cross_dataset_comparison_is_labelled_not_comparable(client, state):
    _import_committed(state)
    api, u = _api_for(client, "aud1")
    at = AppTest.from_function(_script, args=("evaluation", api, u), default_timeout=60).run()
    sel = {s.label: s for s in at.selectbox}
    names = list(sel["Comparison run (B)"].options)
    sel["Comparison run (B)"].select(next(n for n in names if n.startswith("2.0.0 FRESH"))).run()
    assert not at.exception
    assert any("NOT comparable" in m.value for m in at.markdown)
