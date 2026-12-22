"""Shared secret-pattern scanner (used by the test-suite, CI and scripts/scan_secrets.py)."""

import re
from pathlib import Path

PATTERNS: dict[str, re.Pattern[str]] = {
    "openai-style key": re.compile(r"\bsk-[A-Za-z0-9]{20,}"),
    "aws access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "github token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    "bearer literal": re.compile(r"(?i)authorization\s*[:=]\s*['\"]bearer\s+[A-Za-z0-9._-]{16,}"),
    "assigned secret": re.compile(
        r"""(?i)\b(api[_-]?key|secret|password)\b\s*=\s*['"][A-Za-z0-9/+_\-]{16,}['"]"""
    ),
    "checkpoint key literal": re.compile(r"LOANFLOW_AUDIT_CHECKPOINT_KEY\s*=\s*\S{8,}"),
}
SKIP_SUFFIXES = {".db", ".png", ".pyc", ".pdf"}
SKIP_NAMES = {"secretscan.py", "test_no_secrets.py"}  # they contain the patterns themselves


def scan_text(text: str) -> list[str]:
    return [label for label, pat in PATTERNS.items() if pat.search(text)]


def scan_files(files: list[Path], root: Path) -> list[str]:
    hits = []
    for f in files:
        if f.name in SKIP_NAMES or f.suffix in SKIP_SUFFIXES or not f.is_file():
            continue
        for label in scan_text(f.read_text(encoding="utf-8", errors="ignore")):
            hits.append(f"{f.relative_to(root)}: {label}")
    return hits
