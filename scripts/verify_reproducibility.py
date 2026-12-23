"""Re-run every committed mock evaluation with the code that PRODUCED it and require the recorded metrics digest.

Each report in evals/runs/index.json names its ``code_commit``. Runs recorded by an earlier commit are reproduced in a temporary
git worktree of that commit (the metric set evolved, so the current code legitimately produces a different digest for them);
runs marked ``current`` are reproduced with the working tree, so any behaviour change since recording shows up as a MISMATCH.

This is a REPRODUCIBILITY check, not an acceptance gate. A run whose gates FAIL (the 2.0.0 fresh held-out, the 3.0.0 held-out if it
fails) must still reproduce its digest; the gate result is printed and never converted to success.
Skipped on purpose: the original baseline (scripts/verify_baseline.py) and real-model runs (never re-run by CI).
Usage: python scripts/verify_reproducibility.py
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_ROLES = {"original_baseline", "ollama_baseline"}


def _run(root: Path, env: dict, ds: str, split: str, digest: str) -> tuple[bool, str]:
    out = subprocess.run([sys.executable, str(root / "scripts" / "run_evaluation.py"), "--dataset", ds, "--split", split, "--expect-digest", digest], cwd=root, env=env, capture_output=True, text=True)  # fmt: skip
    overall = next(
        (ln.split()[1] for ln in out.stdout.splitlines() if ln.startswith("OVERALL:")), "?"
    )
    return "digest MATCHES" in out.stdout, overall


def main() -> int:
    index = json.loads((ROOT / "evals" / "runs" / "index.json").read_text(encoding="utf-8"))["runs"]
    by_commit: dict[str, list[dict]] = {}
    for info in index.values():
        if info["role"] in SKIP_ROLES:
            continue
        rep = json.loads((ROOT / info["file"]).read_text(encoding="utf-8"))
        by_commit.setdefault(info["code_commit"], []).append(rep)
    bad = 0
    for commit, reps in sorted(by_commit.items()):
        with tempfile.TemporaryDirectory() as tmp:
            root, env, wt = ROOT, dict(os.environ), None
            if commit != "current":
                wt = Path(tmp) / "pinned"
                r = subprocess.run(["git", "worktree", "add", "--detach", str(wt), commit], cwd=ROOT, capture_output=True, text=True)  # fmt: skip
                if r.returncode:
                    print(f"MISMATCH    cannot check out {commit}: {r.stderr.strip()}")
                    bad += len(reps)
                    continue
                root, env["PYTHONPATH"] = wt, str(wt / "src")
            try:
                for rep in reps:
                    ds = f"{rep['dataset']['id']}-{rep['dataset']['version']}"
                    ok, overall = _run(
                        root, env, ds, rep["dataset"]["split"], rep["metrics_digest"]
                    )
                    print(f"{'reproduced ' if ok else 'MISMATCH   '} code={commit:<8} {ds} {rep['dataset']['split']:<10} gate result {overall:<8} {rep['metrics_digest'][:12]}")  # fmt: skip
                    bad += not ok
            finally:
                if wt:
                    subprocess.run(
                        ["git", "worktree", "remove", "--force", str(wt)],
                        cwd=ROOT,
                        capture_output=True,
                    )
                    subprocess.run(["git", "worktree", "prune"], cwd=ROOT, capture_output=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
