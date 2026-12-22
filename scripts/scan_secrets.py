"""Scan git-tracked (and untracked, non-ignored) files for secret patterns. Exit 1 on any hit."""

import subprocess
import sys
from pathlib import Path

from loanflow.secretscan import scan_files

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    names = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.splitlines()  # fmt: skip
    hits = scan_files([ROOT / n for n in names], ROOT)
    for h in hits:
        print(f"SECRET PATTERN: {h}")
    print(f"scanned {len(names)} files: {'FAILED' if hits else 'no secret patterns found'}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
