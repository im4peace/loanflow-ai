"""Regenerate the committed golden dataset (deterministic). Usage: python scripts/build_eval_dataset.py"""

from loanflow.evaluation.builder import DATASET_ID, VERSION, build_cases
from loanflow.evaluation.datasets import DATASET_DIR, write_dataset

CHANGELOG = [
    "1.0.0: initial dataset; 60 development + 60 held-out synthetic cases across 12 categories."
]

if __name__ == "__main__":
    out = DATASET_DIR / f"{DATASET_ID}-{VERSION}"
    m = write_dataset(
        out,
        build_cases(),
        dict(
            dataset_id=DATASET_ID,
            version=VERSION,
            description="Synthetic loan-origination evaluation cases with specification-derived labels.",
            generator="loanflow.evaluation.builder",
            changelog=CHANGELOG,
        ),
    )
    print(out, {k: sum(v.values()) for k, v in m.counts.items()})
