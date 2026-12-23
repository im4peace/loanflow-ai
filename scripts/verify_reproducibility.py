"""Re-run every committed Phase 5.1 mock evaluation with the CURRENT code and require the recorded metrics digests.

This is a REPRODUCIBILITY check, not an acceptance gate. A run whose gates FAIL (e.g. the 2.0.0 fresh held-out) must still reproduce
its recorded digest; whether a gate passes is reported by scripts/run_evaluation.py and is never converted to success here.
A digest mismatch means the code changed behaviour since the report was recorded: re-run, review and re-commit the reports.
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    index = json.loads((ROOT / "evals" / "runs" / "index.json").read_text(encoding="utf-8"))["runs"]
    bad = 0
    for info in sorted(index.values(), key=lambda v: v["file"]):
        if info["role"] == "original_baseline":
            continue  # reproduced by scripts/verify_baseline.py with the ORIGINAL code
        if info["role"] == "ollama_baseline":
            continue  # a real model: preserved as recorded, never re-run or reproduced by CI
        rep = json.loads((ROOT / info["file"]).read_text(encoding="utf-8"))
        ds = f"{rep['dataset']['id']}-{rep['dataset']['version']}"
        split = rep["dataset"]["split"]
        out = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "run_evaluation.py"),
                "--dataset",
                ds,
                "--split",
                split,
                "--expect-digest",
                rep["metrics_digest"],
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        ok = "digest MATCHES" in out.stdout
        overall = next(
            (ln.split()[1] for ln in out.stdout.splitlines() if ln.startswith("OVERALL:")), "?"
        )
        print(
            f"{'reproduced ' if ok else 'MISMATCH   '} {ds} {split:<10} gate result {overall:<10} {rep['metrics_digest'][:12]}"
        )
        bad += not ok
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
