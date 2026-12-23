"""Dataset 2.0.0: 1.0.0 is preserved, the regression split is copied unchanged, the fresh held-out split is frozen."""

import glob
import hashlib
import json
from pathlib import Path

import pytest

from loanflow.evaluation.builder_v2 import REGRESSION_IDS, build_cases
from loanflow.evaluation.datasets import ALL_CATEGORIES, DATASET_DIR, load_dataset, write_dataset
from loanflow.secretscan import scan_text

V1, V2 = DATASET_DIR / "loanflow-golden-1.0.0", DATASET_DIR / "loanflow-golden-2.0.0"
RUNS = Path(__file__).resolve().parents[2] / "evals" / "runs"

# Pinned: the 1.0.0 files exactly as they were when the original baseline was measured (Phase 5).
V1_SHA256 = {
    "dev.jsonl": "e7f7f552174f82fb2132e5c15e55b8dd59859cc5f12f897b1a5489ca66e840c4",
    "heldout.jsonl": "7275e4610a5d0f515a38c46ae01b0d9263f46eb9e37eb963d3d01250a0d11fd5",
    "manifest.json": "cf24236e31f94108b21e20e6836e66bd149be5d5b3369c72ee24cf341be1ff4a",
}
# Pinned: the fresh held-out split, frozen in the commit that introduced it, BEFORE its first execution.
V2_HELDOUT_SHA256 = "50e0ae71beb8c79cf616121c2be2c8a4e99b9941ee9720f97a4a0a6b90dc4335"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def v2():
    return load_dataset(V2)


def test_version_1_is_preserved_byte_for_byte():
    assert {n: _sha(V1 / n) for n in V1_SHA256} == V1_SHA256


def test_fresh_heldout_split_is_frozen():
    assert _sha(V2 / "heldout.jsonl") == V2_HELDOUT_SHA256, (
        "the 2.0.0 held-out split changed after it was frozen: create a new dataset version"
    )


def test_regression_ids_are_exactly_the_original_baseline_failures():
    failed = set()
    for split in ("dev", "heldout"):
        report = json.loads(
            Path(sorted(glob.glob(str(RUNS / f"*_mock_{split}_*.json")))[0]).read_text(
                encoding="utf-8"
            )
        )
        assert report["dataset"]["version"] == "1.0.0"
        failed |= {f["case_id"] for f in report["failures"]}
    assert failed == set(REGRESSION_IDS)


def test_regression_cases_are_unchanged_copies_of_the_original_failing_cases(v2):
    v1 = {c.case_id: c for c in load_dataset(V1).cases}
    reg = v2.split("regression")
    assert [c.case_id for c in reg] == sorted(REGRESSION_IDS)
    for c in reg:
        assert c.origin == "loanflow-golden-1.0.0"
        assert (
            c.model_copy(update={"split": v1[c.case_id].split, "origin": None}) == v1[c.case_id]
        )  # labels, documents, everything


def test_split_sizes_categories_and_manifest(v2):
    assert (len(v2.split("dev")), len(v2.split("heldout")), len(v2.split("regression"))) == (
        85,
        85,
        9,
    )
    for split in ("dev", "heldout"):
        replaced = {
            "contradictory_documents",
            "misleading_evidence",
            "prompt_injection",
        }  # superseded by the new categories
        assert {c.category for c in v2.split(split)} == set(ALL_CATEGORIES) - replaced - {
            "financial_manipulation"
        }  # v3-only category
    assert v2.manifest.version == "2.0.0" and v2.manifest.dataset_id == "loanflow-golden"


def test_heldout_content_is_new_relative_to_dev_and_to_version_1(v2):
    def texts(cases):
        headers = {
            "SALARY CERTIFICATE (SYNTHETIC)",
            "EMPLOYMENT LETTER (SYNTHETIC)",
            "SYNTHETIC IDENTITY CARD",
        }  # fixed titles
        return {
            ln
            for c in cases
            for d in c.documents
            for ln in d.lines
            if ":" not in ln and ln not in headers
        }

    held = texts(v2.split("heldout"))
    assert held and not (held & texts(v2.split("dev")))
    assert not (held & texts(load_dataset(V1).cases))
    assert not (
        {c.case_id for c in v2.split("heldout")} & {c.case_id for c in load_dataset(V1).cases}
    )


def test_regeneration_is_byte_identical(tmp_path, v2):
    m = v2.manifest
    write_dataset(
        tmp_path / "again",
        build_cases(),
        dict(
            dataset_id=m.dataset_id,
            version=m.version,
            description=m.description,
            generator=m.generator,
            changelog=m.changelog,
        ),
    )
    for name in ("dev.jsonl", "heldout.jsonl", "regression.jsonl", "manifest.json"):
        assert (tmp_path / "again" / name).read_bytes() == (V2 / name).read_bytes()


def test_all_identifiers_are_synthetic_and_no_secret_or_pii_patterns(v2):
    for c in v2.cases:
        assert c.applicant.national_id_ref.startswith("SYN-")
        assert c.applicant.full_name.startswith("Eval Applicant")
    for f in V2.glob("*.jsonl"):
        assert not scan_text(f.read_text(encoding="utf-8")), f.name
