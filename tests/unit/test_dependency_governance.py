"""Guards for reproducible, auditable dependencies and a least-privilege CI definition."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _pins(name: str) -> dict[str, str]:
    text = (ROOT / name).read_text(encoding="utf-8")
    return {
        m.group(1).lower().replace("_", "-"): m.group(2)
        for m in re.finditer(r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)", text, re.M)
    }


def _declared(extra: bool, groups: tuple[str, ...] = ("dev", "api", "ui")) -> list[str]:
    proj = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    reqs = list(proj["dependencies"])
    if extra:
        for g in groups:
            reqs += proj["optional-dependencies"][g]
    return [re.split(r"[<>=!~ ;\[]", r, maxsplit=1)[0].lower().replace("_", "-") for r in reqs]


def test_every_direct_dependency_is_pinned_with_hashes_in_the_lock_files():
    for lock, extra, groups in (
        ("requirements.lock", False, ()),
        ("requirements-app.lock", True, ("api", "ui")),
        ("requirements-dev.lock", True, ("dev", "api", "ui")),
    ):
        pins, text = _pins(lock), (ROOT / lock).read_text(encoding="utf-8")
        assert all(name in pins for name in _declared(extra, groups)), lock
        # every pinned requirement carries at least one sha256 hash
        blocks = re.split(r"\n(?=[A-Za-z0-9_.-]+==)", text)[1:]
        assert blocks and all("--hash=sha256:" in b for b in blocks), lock


def test_dev_lock_is_a_superset_of_the_runtime_lock_with_equal_versions():
    runtime, dev = _pins("requirements.lock"), _pins("requirements-dev.lock")
    assert all(dev.get(k) == v for k, v in runtime.items())
    assert {"pytest", "pytest-cov", "ruff"} <= set(dev)
    app = _pins("requirements-app.lock")
    assert all(app.get(k) == v for k, v in runtime.items())
    assert all(dev.get(k) == v for k, v in app.items())
    assert {"fastapi", "uvicorn", "argon2-cffi", "streamlit"} <= set(app)
    assert not {"pytest", "ruff"} & set(app)  # the demo lock carries no test tooling


def test_optional_app_dependencies_never_leak_into_the_core_lock():
    core = _pins("requirements.lock")
    assert not {"fastapi", "uvicorn", "streamlit", "argon2-cffi", "pandas"} & set(core)


def test_runtime_dependency_set_stays_small_and_declared():
    assert sorted(_declared(False)) == [
        "langgraph",
        "pydantic",
        "tzdata",
    ]  # adding one is a decision


def test_pdf_handling_adds_no_dependency():
    assert not {"pypdf", "pdfminer-six", "pymupdf", "pdfplumber"} & set(_pins("requirements.lock"))


def test_ci_is_least_privilege_and_audits_dependencies():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "contents: read" in ci and "pull_request_target" not in ci and "${{ secrets." not in ci
    assert "pip-audit" in ci and "--require-hashes" in ci and "scan_secrets.py" in ci
    assert 'LANGSMITH_TRACING: "false"' in ci
    for v in ("3.11", "3.12", "3.13"):
        assert f'"{v}"' in ci
    assert re.findall(r"uses: (\S+)", ci) and all("@v" in u for u in re.findall(r"uses: (\S+)", ci))


def test_build_backend_is_modern_enough_for_current_packaging_metadata():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "setuptools>=77" in cfg["build-system"]["requires"][0]
    assert cfg["project"]["requires-python"] == ">=3.11"
