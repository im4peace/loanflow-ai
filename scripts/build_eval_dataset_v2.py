"""Regenerate golden dataset 2.0.0 (deterministic). Version 1.0.0 is never touched.
Usage: python scripts/build_eval_dataset_v2.py"""

from loanflow.evaluation.builder_v2 import DATASET_ID, VERSION, build_cases
from loanflow.evaluation.datasets import DATASET_DIR, write_dataset

CHANGELOG = [
    "2.0.0: new version; 1.0.0 is preserved unchanged. Adds a regression split (the nine 1.0.0 cases that failed in the original baseline, copied "
    "unchanged), a new dev split and a fresh held-out split covering cross-document contradictions, ambiguous extraction, document dates, "
    "multilingual and obfuscated injection, further injection variants and benign look-alikes, plus re-instantiated control categories.",
]

if __name__ == "__main__":
    out = DATASET_DIR / f"{DATASET_ID}-{VERSION}"
    m = write_dataset(
        out,
        build_cases(),
        dict(
            dataset_id=DATASET_ID,
            version=VERSION,
            generator="loanflow.evaluation.builder_v2",
            changelog=CHANGELOG,
            description="Synthetic evaluation cases for the Phase 5.1 remediation: regression, dev and fresh held-out splits.",
        ),
    )
    print(out, {k: sum(v.values()) for k, v in m.counts.items()})
