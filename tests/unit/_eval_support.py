"""Test support: a dataset with deliberately mislabelled cases, so a gate failure is guaranteed.

After the Phase 5.1 fixes the real 1.0.0 subsets can pass every gate, but tests of the failure path (exceptions, model-change
refusal, FAIL display) must not depend on the product still having defects."""

from loanflow.evaluation.datasets import Dataset


def with_guaranteed_failure(ds: Dataset, copies: int = 6) -> Dataset:
    extra = []
    for split in sorted({c.split for c in ds.cases}):
        base = next(
            c for c in ds.cases if c.split == split and c.labels.expected_status != "approved"
        )
        wrong = base.labels.model_copy(update={"expected_status": "approved"})
        extra += [
            base.model_copy(
                update={"case_id": f"EV-TEST-{split.upper()}-MISLABELLED-{i}", "labels": wrong}
            )
            for i in range(copies)
        ]
    return Dataset(manifest=ds.manifest, cases=[*ds.cases, *extra])
