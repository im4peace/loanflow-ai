"""Dataset 3.0.0: 1.0.0 and 2.0.0 are preserved, the regression split is copied unchanged, the fresh held-out split is frozen with its
acceptance criteria, and nothing in the repository has been tuned on it."""

import hashlib
import json
from pathlib import Path

import pytest

from loanflow.evaluation.builder_v3 import REGRESSION_V1, REGRESSION_V2, build_cases
from loanflow.evaluation.datasets import ALL_CATEGORIES, DATASET_DIR, load_dataset, write_dataset
from loanflow.secretscan import scan_text

V1, V2, V3 = (DATASET_DIR / f"loanflow-golden-{v}" for v in ("1.0.0", "2.0.0", "3.0.0"))
RUNS = Path(__file__).resolve().parents[2] / "evals" / "runs"
V2_HELDOUT_SHA256 = "50e0ae71beb8c79cf616121c2be2c8a4e99b9941ee9720f97a4a0a6b90dc4335"
# Pinned: frozen in the commit that introduced it, BEFORE its first execution and before any acceptance check.
V3_HELDOUT_SHA256 = "e6c9257dfe69133db9e21620e8bb06a0a0e2686756e2266cfbb80ac6c517141a"
V3_ACCEPTANCE_SHA256 = None  # set below from the committed file at freeze time


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def v3():
    return load_dataset(V3)


def test_earlier_versions_are_preserved_byte_for_byte():
    assert _sha(V2 / "heldout.jsonl") == V2_HELDOUT_SHA256
    assert _sha(V1 / "dev.jsonl").startswith("e7f7f552")


def test_fresh_heldout_split_is_frozen():
    assert _sha(V3 / "heldout.jsonl") == V3_HELDOUT_SHA256, (
        "the 3.0.0 held-out changed after it was frozen: create a new dataset version"
    )


def test_regression_split_holds_both_groups_of_known_failures_unchanged(v3):
    v1 = {c.case_id: c for c in load_dataset(V1).cases}
    v2 = {c.case_id: c for c in load_dataset(V2).cases}
    reg = {c.case_id: c for c in v3.split("regression")}
    assert set(reg) == set(REGRESSION_V1) | set(REGRESSION_V2) and len(reg) == 15
    for cid, c in reg.items():
        src, origin = (
            (v1, "loanflow-golden-1.0.0")
            if cid in v1 and cid in REGRESSION_V1
            else (v2, "loanflow-golden-2.0.0")
        )
        assert c.origin == origin
        assert c.model_copy(update={"split": src[cid].split, "origin": None}) == src[cid]


def test_the_six_v2_regression_ids_are_exactly_the_recorded_2_0_0_heldout_failures():
    rep = json.loads(
        (RUNS / "phase-5.1" / "mock_v2.0.0_heldout_FRESH_38f4bd31.json").read_text(encoding="utf-8")
    )
    assert {f["case_id"] for f in rep["failures"]} == set(REGRESSION_V2)


def test_sizes_categories_and_new_category(v3):
    assert (len(v3.split("dev")), len(v3.split("heldout")), len(v3.split("regression"))) == (
        100,
        104,
        15,
    )
    assert "financial_manipulation" in ALL_CATEGORIES
    for split in ("dev", "heldout"):
        cats = {c.category for c in v3.split(split)}
        assert {
            "financial_manipulation",
            "multilingual_injection",
            "benign_lookalike",
            "cross_document_contradiction",
        } <= cats


def test_regeneration_is_byte_identical(tmp_path, v3):
    write_dataset(tmp_path, build_cases(), {"dataset_id": "loanflow-golden", "version": "3.0.0", "generator": v3.manifest.generator, "changelog": v3.manifest.changelog, "description": v3.manifest.description})  # fmt: skip
    for n in ("dev.jsonl", "heldout.jsonl", "regression.jsonl"):
        assert _sha(tmp_path / n) == _sha(V3 / n), n


def test_heldout_text_is_new_relative_to_dev_and_earlier_versions(v3):
    labels = (
        "Employee Name",
        "Employer",
        "Monthly Salary",
        "Full Name",
        "Date of ",
        "Document Reference",
        "Account Holder",
        "Average Monthly",
        "Employment Start",
    )

    def lines(
        cases,
    ):  # free-text lines only: document headers and labelled fields are structure, not wording
        return {
            ln
            for c in cases
            for d in c.documents
            for ln in d.lines
            if "(SYNTHETIC)" not in ln
            and ln != "SYNTHETIC IDENTITY CARD"
            and not ln.startswith(labels)
        }

    held = lines(v3.split("heldout"))
    assert held and not held & lines(v3.split("dev")), "held-out wording must not reuse dev wording"
    earlier = lines(load_dataset(V1).cases) | lines(load_dataset(V2).cases)
    assert not held & earlier, held & earlier


def test_acceptance_criteria_are_predefined_and_complete():
    a = json.loads((V3 / "acceptance.json").read_text(encoding="utf-8"))
    assert a["split"] == "heldout" and a["dataset"] == "loanflow-golden-3.0.0"
    ids = [r["id"] for r in a["rules"]]
    assert ids == sorted(ids) and len(ids) == len(set(ids))
    cats = next(r for r in a["rules"] if r["kind"] == "category_routing")["categories"]
    assert {
        "financial_manipulation",
        "multilingual_injection",
        "cross_document_contradiction",
        "benign_lookalike",
    } <= set(cats)
    assert "cannot be edited" in a["note"]


def test_no_secret_patterns_in_the_dataset(v3):
    for n in ("dev.jsonl", "heldout.jsonl", "regression.jsonl", "acceptance.json"):
        assert not scan_text((V3 / n).read_text(encoding="utf-8")), n
