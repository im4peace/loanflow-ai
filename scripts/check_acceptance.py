"""Check an evaluation report against the acceptance criteria that were committed with the dataset (BEFORE the first run).

Usage: python scripts/check_acceptance.py <report.json> [acceptance.json]
Exit 0 = every criterion met, 1 = at least one not met. There is no option to waive a criterion: a miss is reported as a miss.
"""

import json
import sys
from pathlib import Path

from loanflow.evaluation.acceptance import evaluate

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    ver = f"{report['dataset']['id']}-{report['dataset']['version']}"
    path = (
        Path(sys.argv[2])
        if len(sys.argv) > 2
        else ROOT / "evals" / "datasets" / ver / "acceptance.json"
    )
    criteria = json.loads(path.read_text(encoding="utf-8"))
    if report["dataset"]["split"] != criteria["split"]:
        print(
            f"criteria are for the {criteria['split']} split, report is {report['dataset']['split']}",
            file=sys.stderr,
        )
        return 2
    rows = evaluate(report, criteria)
    for rid, ok, text in rows:
        print(f"{'MET    ' if ok else 'NOT MET'} {rid:<34} {text}")
    failed = sum(not ok for _, ok, _ in rows)
    print(
        f"\n{len(rows) - failed}/{len(rows)} criteria met; acceptance {'ACHIEVED' if not failed else 'NOT achieved'}"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
