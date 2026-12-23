"""Grounding-scorer calibration sets 2.0.0 and 3.0.0 are frozen: their bytes are pinned, and the measured results are recorded."""

import hashlib
import json

import pytest

from loanflow.evaluation.scorer import CALIBRATION_DIR, measure, wilson

PINNED = {  # a change needs a NEW version, never an edit
    "narratives-2.0.0": "7efda72b736e0472040eddf492610be7a231bd8e4ec1c6fa12e9840ae77760bb",
    "narratives-3.0.0": "7130216070fdd9c0653b6f9be879235f294018b852d7e206e380c9808cfc2adf",
}


@pytest.mark.parametrize("name,digest", PINNED.items())
def test_calibration_files_are_frozen(name, digest):
    assert hashlib.sha256((CALIBRATION_DIR / f"{name}.jsonl").read_bytes()).hexdigest() == digest


def test_first_measurements_are_preserved_and_match_the_documented_numbers():
    first2 = json.loads(
        (CALIBRATION_DIR / "results-2.0.0-first-run.json").read_text(encoding="utf-8")
    )
    assert (first2["tp"], first2["fn"], first2["fp"], first2["tn"]) == (27, 13, 0, 40)
    first3 = json.loads(
        (CALIBRATION_DIR / "results-3.0.0-first-run.json").read_text(encoding="utf-8")
    )
    assert (first3["tp"], first3["fn"], first3["fp"], first3["tn"]) == (29, 3, 3, 29)
    assert first3["calibration_sha256"] == PINNED["narratives-3.0.0"]


def test_fresh_set_still_reproduces_its_recorded_result_with_the_current_scorer():
    m = measure(CALIBRATION_DIR / "narratives-3.0.0.jsonl")
    assert (m["tp"], m["fn"], m["fp"], m["tn"]) == (
        29,
        3,
        3,
        29,
    )  # a scorer change that moves this must be a new, re-measured version
    assert m["recall"] == 0.9062 and m["precision"] == 0.9062
    assert m["false_positive_rate"] == 0.0938 and m["false_negative_rate"] == 0.0938
    assert "FRESH" in m["provenance"]


def test_sets_are_balanced_and_labelled():
    for name in PINNED:
        rows = [
            json.loads(x)
            for x in (CALIBRATION_DIR / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        labels = [r["label"] for r in rows]
        assert set(labels) == {"grounded", "ungrounded"} and labels.count(
            "grounded"
        ) == labels.count("ungrounded")
        assert len({r["id"] for r in rows}) == len(rows)


def test_wilson_interval_is_sane():
    lo, hi = wilson(29, 32)
    assert 0.74 < lo < 0.81 and 0.95 < hi < 1.0
    assert wilson(0, 0) is None and wilson(0, 10)[0] == 0.0
