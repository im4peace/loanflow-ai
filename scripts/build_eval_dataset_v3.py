"""Regenerate golden dataset 3.0.0 (deterministic). Versions 1.0.0 and 2.0.0 are never touched.
Usage: python scripts/build_eval_dataset_v3.py [--dev-only]

--dev-only writes the dev and regression splits only (used while the detector was developed, before the held-out was authored)."""

import sys

from loanflow.evaluation.builder_v3 import DATASET_ID, VERSION, build_cases
from loanflow.evaluation.datasets import DATASET_DIR, write_dataset

CHANGELOG = [
    "3.0.0: new version; 1.0.0 and 2.0.0 are preserved unchanged. Regression split = the nine 1.0.0 baseline failures plus the six 2.0.0 held-out "
    "failures, copied unchanged. New dev and fresh held-out splits: three-document contradictions, bank-statement and letter ambiguity, more document "
    "dates, multilingual and obfuscated injection, financial manipulation, role-impersonation and override-synonym variants, a larger benign set.",
]

if __name__ == "__main__":
    out = DATASET_DIR / f"{DATASET_ID}-{VERSION}"
    m = write_dataset(
        out,
        build_cases(include_heldout="--dev-only" not in sys.argv),
        dict(dataset_id=DATASET_ID, version=VERSION, generator="loanflow.evaluation.builder_v3", changelog=CHANGELOG,
             description="Synthetic evaluation cases for Phase 5.2: regression, dev and fresh held-out splits."),
    )  # fmt: skip
    print(out, {k: sum(v.values()) for k, v in m.counts.items()})
