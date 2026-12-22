"""Reproduce the ORIGINAL Phase 5 baseline (dataset 1.0.0) with the ORIGINAL code and compare it with the committed reports.

The baseline measured the pre-remediation system, so it can only be reproduced by the code at BASELINE_COMMIT. This script checks
that commit out into a temporary worktree, runs the dev and held-out splits there, and requires the metrics digests to equal the
ones in evals/runs/. It is a REPRODUCIBILITY check of historical evidence, not a release acceptance gate: the baseline gates failed
(routing 90.0%, reason 86.7%, injection detection 42.9% on held-out) and still do.

Usage: python scripts/verify_baseline.py        (needs git history that contains BASELINE_COMMIT)
Exit 0 = both digests reproduced, 1 = mismatch or commit unavailable.
"""

import glob
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE_COMMIT = "9d8c27e907ae076c1fd1d1442c03557ae673f1d7"
EXPECTED = {"dev": "fe53feef2136607b43f4ccecb47d74caf7e8699f9b6ceea1299707776fae27c2", "heldout": "d003974572095c67cd4ed39932ba4efead4289e9ceca65ad47af53d7ce1012f6"}  # fmt: skip


def committed_digest(split: str) -> str:
    path = sorted(glob.glob(str(ROOT / "evals" / "runs" / f"*_mock_{split}_*.json")))[
        0
    ]  # the original Phase 5 report
    return json.loads(Path(path).read_text(encoding="utf-8"))["metrics_digest"]


def main() -> int:
    for split, want in EXPECTED.items():
        if committed_digest(split) != want:
            print(
                f"committed {split} report digest differs from the recorded baseline",
                file=sys.stderr,
            )
            return 1
    with tempfile.TemporaryDirectory() as tmp:
        wt = Path(tmp) / "baseline"
        r = subprocess.run(
            ["git", "worktree", "add", "--detach", str(wt), BASELINE_COMMIT],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if r.returncode:
            print(f"cannot check out {BASELINE_COMMIT}: {r.stderr.strip()}", file=sys.stderr)
            return 1
        try:
            env = {**os.environ, "PYTHONPATH": str(wt / "src")}
            for split, want in EXPECTED.items():
                out = subprocess.run(
                    [
                        sys.executable,
                        str(wt / "scripts" / "run_evaluation.py"),
                        "--split",
                        split,
                        "--expect-digest",
                        want,
                    ],
                    cwd=wt,
                    env=env,
                    capture_output=True,
                    text=True,
                )
                ok = "digest MATCHES" in out.stdout
                print(
                    f"baseline {split}: {'reproduced' if ok else 'NOT reproduced'} ({want[:12]}...)"
                )
                if not ok:
                    print(out.stdout[-800:], out.stderr[-400:], file=sys.stderr)
                    return 1
        finally:
            subprocess.run(
                ["git", "worktree", "remove", "--force", str(wt)], cwd=ROOT, capture_output=True
            )
            subprocess.run(["git", "worktree", "prune"], cwd=ROOT, capture_output=True)
    print("original baseline reproduced exactly with the original code")
    return 0


if __name__ == "__main__":
    sys.exit(main())
