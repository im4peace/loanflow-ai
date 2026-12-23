"""Predefined acceptance criteria are evaluated mechanically against a stored report; there is no waiver path."""

import json
from pathlib import Path

from loanflow.evaluation.acceptance import check_report, evaluate, load_criteria

RUN = (
    Path(__file__).resolve().parents[2]
    / "evals"
    / "runs"
    / "phase-5.2"
    / "mock_v3.0.0_heldout_FRESH_56b9ae80.json"
)


def _report():
    return json.loads(RUN.read_text(encoding="utf-8"))


def test_recorded_fresh_heldout_misses_are_reported_not_hidden():
    res = check_report(_report())
    assert (res["met"], res["total"]) == (10, 17)
    unmet = {r["id"] for r in res["rows"] if not r["met"]}
    assert unmet == {
        "AC-01",
        "AC-02",
        "AC-03",
        "AC-04",
        "AC-09:multilingual_injection",
        "AC-09:injection_variants",
        "AC-09:approval_impersonation",
    }


def test_no_criteria_for_other_splits_or_datasets():
    rep = _report()
    rep["dataset"]["split"] = "dev"
    assert check_report(rep) is None  # criteria apply to the frozen held-out only
    assert load_criteria("loanflow-golden", "1.0.0") is None


def test_rule_kinds_and_missing_metrics_fail_closed():
    rep = {"overall": "PASS", "metrics": [{"key": "m", "value": None, "numerator": None, "denominator": None, "detail": {"by_category": {"a": {"n": 0, "routing_correct": 0}}}},
                                         {"key": "routing_accuracy", "value": 1, "numerator": 1, "denominator": 1, "detail": {"by_category": {"a": {"n": 0, "routing_correct": 0}}}}]}  # fmt: skip
    rules = [{"id": "1", "kind": "overall"}, {"id": "2", "kind": "metric", "metric": "m", "comparator": ">=", "threshold": 0.5},
             {"id": "3", "kind": "metric", "metric": "absent", "comparator": ">=", "threshold": 0.5},
             {"id": "4", "kind": "metric", "metric": "routing_accuracy", "comparator": "<=", "threshold": 0.5},
             {"id": "5", "kind": "category_routing", "categories": ["a", "zz"], "threshold": 0.5}]  # fmt: skip
    got = {i: ok for i, ok, _ in evaluate(rep, {"rules": rules})}
    assert got == {"1": True, "2": False, "3": False, "4": False, "5:a": False, "5:zz": False}
