"""Lightweight secret scan over tracked-style files (CI also runs this on every push)."""

import subprocess
from pathlib import Path

from loanflow.secretscan import scan_files, scan_text

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".git", ".venv", "__pycache__", ".ruff_cache", ".pytest_cache", "node_modules"}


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
    assert not scan_files(_files(), ROOT)


def test_scanner_detects_planted_secrets():
    planted = {
        "openai-style key": "sk-" + "A1" * 15,
        "aws access key": "AKIA" + "B" * 16,
        "private key block": "-----BEGIN RSA PRIVATE KEY-----",
        "github token": "ghp_" + "c" * 36,
        "assigned secret": 'api_key = "' + "d" * 20 + '"',
        "checkpoint key literal": "LOANFLOW_AUDIT_CHECKPOINT_KEY=" + "e" * 20,
    }
    for label, text in planted.items():
        assert label in scan_text(text), label
    assert scan_text("monthly salary 20000, no secrets here") == []


def test_env_files_are_ignored_and_example_has_empty_key():
    ignore = (ROOT / ".gitignore").read_text()
    assert ".env" in ignore and "!.env.example" in ignore
    example = (ROOT / ".env.example").read_text().splitlines()
    assert "LLM_API_KEY=" in example  # placeholder stays empty
    assert not (ROOT / ".env").exists() or ".env" in ignore
