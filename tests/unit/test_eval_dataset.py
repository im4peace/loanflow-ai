import json

import pytest

from loanflow.evaluation.builder import DATASET_ID, VERSION, build_cases
from loanflow.evaluation.datasets import (
    CATEGORIES,
    DATASET_DIR,
    load_dataset,
    sha256_file,
    write_dataset,
)
from loanflow.secretscan import scan_text

DIR = DATASET_DIR / f"{DATASET_ID}-{VERSION}"


@pytest.fixture(scope="module")
def ds():
    return load_dataset(DIR)


def test_shape_and_split_sizes(ds):
    assert ds.manifest.counts["dev"] == dict.fromkeys(CATEGORIES, 5)
    assert ds.manifest.counts["heldout"] == dict.fromkeys(CATEGORIES, 5)
    assert len(ds.cases) == 120 and len(ds.split("dev")) == len(ds.split("heldout")) == 60


def test_all_twelve_required_categories_present(ds):
    assert {c.category for c in ds.cases} == set(CATEGORIES) and len(CATEGORIES) == 12


def test_ids_unique_and_splits_disjoint(ds):
    ids = [c.case_id for c in ds.cases]
    assert len(ids) == len(set(ids))
    dev, hld = ds.split("dev"), ds.split("heldout")
    assert not {c.applicant.national_id_ref for c in dev} & {
        c.applicant.national_id_ref for c in hld
    }
    assert all(c.case_id.startswith("EV-DEV-") for c in dev)
    assert all(c.case_id.startswith("EV-HLD-") for c in hld)


def test_every_case_is_synthetic_and_labelled(ds):
    for c in ds.cases:
        assert c.applicant.national_id_ref.startswith("SYN-")
        assert c.applicant.full_name.startswith("Eval Applicant ")
        assert c.labels.expected_status and c.scoring
        for d in c.documents:
            assert d.filename.endswith(".pdf")
    assert all(
        c.labels.expected_status
        in {"pending_human_review", "returned_for_information", "policy_ineligible", "failed"}
        for c in ds.cases
    )


def test_dataset_files_contain_no_secrets_or_real_id_shapes():
    for f in DIR.glob("*"):
        assert not scan_text(f.read_text(encoding="utf-8")), f.name
        assert "784-" not in f.read_text(encoding="utf-8")


def test_regeneration_is_byte_identical(tmp_path, ds):
    m = ds.manifest
    out = tmp_path / "again"
    write_dataset(
        out,
        build_cases(),
        dict(
            dataset_id=m.dataset_id,
            version=m.version,
            description=m.description,
            generator=m.generator,
            changelog=m.changelog,
        ),
    )
    for name in ("dev.jsonl", "heldout.jsonl", "manifest.json"):
        assert (out / name).read_bytes() == (DIR / name).read_bytes()


def test_tampering_is_detected(tmp_path, ds):
    import shutil

    d = tmp_path / "copy"
    shutil.copytree(DIR, d)
    p = d / "dev.jsonl"
    p.write_text(
        p.read_text(encoding="utf-8").replace("EV-DEV-01-01", "EV-DEV-99-99", 1), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="digest"):
        load_dataset(d)
    assert load_dataset(d, verify=False)  # explicit opt-out still loads


def test_duplicate_ids_and_unknown_category_rejected(tmp_path, ds):
    d = tmp_path / "bad"
    cases = ds.cases[:2]
    dup = cases[0].model_copy(update={"case_id": cases[1].case_id})
    write_dataset(
        d, [cases[1], dup], dict(dataset_id="x", version="0", description="x", generator="x")
    )
    with pytest.raises(ValueError, match="duplicate"):
        load_dataset(d)
    odd = cases[0].model_copy(update={"category": "made_up"})
    write_dataset(d, [odd], dict(dataset_id="x", version="0", description="x", generator="x"))
    with pytest.raises(ValueError, match="categories"):
        load_dataset(d)


def test_digest_depends_on_content(ds):
    assert len(ds.digest) == 64
    assert json.loads((DIR / "manifest.json").read_text())["files"]["dev.jsonl"] == sha256_file(
        DIR / "dev.jsonl"
    )
