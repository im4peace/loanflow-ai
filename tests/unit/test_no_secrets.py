"""Lightweight secret scan over tracked-style files (CI also runs this on every push)."""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATTERNS = {
    "openai-style key": re.compile(r"\bsk-[A-Za-z0-9]{20,}"),
    "aws access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "github token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    "bearer literal": re.compile(r"(?i)authorization\s*[:=]\s*['\"]bearer\s+[A-Za-z0-9._-]{16,}"),
    "assigned secret": re.compile(
        r"""(?i)\b(api[_-]?key|secret|password)\b\s*=\s*['"][A-Za-z0-9/+_\-]{16,}['"]"""
    ),
}
SKIP_DIRS = {".git", ".venv", "__pycache__", ".ruff_cache", ".pytest_cache", "node_modules"}
SKIP_FILES = {"test_no_secrets.py"}  # contains the patterns themselves


def _files():
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout.split()  # fmt: skip
        return [ROOT / p for p in out if (ROOT / p).is_file()]
    except (OSError, subprocess.CalledProcessError):
        return [p for p in ROOT.rglob("*") if p.is_file() and not SKIP_DIRS & set(p.parts)]


def test_no_secret_patterns_in_repository_files():
    hits = []
    for f in _files():
        if f.name in SKIP_FILES or f.suffix in {".db", ".png", ".pyc"}:
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        for label, pat in PATTERNS.items():
            if pat.search(text):
                hits.append(f"{f.relative_to(ROOT)}: {label}")
    assert not hits, hits


def test_env_files_are_ignored_and_example_has_empty_key():
    ignore = (ROOT / ".gitignore").read_text()
    assert ".env" in ignore and "!.env.example" in ignore
    example = (ROOT / ".env.example").read_text().splitlines()
    assert "LLM_API_KEY=" in example  # placeholder stays empty
    assert not (ROOT / ".env").exists() or ".env" in ignore
