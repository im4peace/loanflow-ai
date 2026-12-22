"""Enforces architectural principle 1: domain logic is independent of LLM/IO layers."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "loanflow"
PURE_PACKAGES = ["domain", "finance", "policy", "synthetic"]
FORBIDDEN = {
    "loanflow.llm",
    "loanflow.agents",
    "loanflow.api",
    "loanflow.ui",
    "loanflow.persistence",
    "openai",
    "anthropic",
    "langgraph",
    "langchain",
    "fastapi",
    "streamlit",
    "requests",
    "httpx",
    "sqlite3",
    "float",
}


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_pure_packages_do_not_import_forbidden_modules():
    offenders = []
    for pkg in PURE_PACKAGES:
        for f in (SRC / pkg).rglob("*.py"):
            for name in _imports(f):
                if any(name == b or name.startswith(b + ".") for b in FORBIDDEN):
                    offenders.append(f"{f.relative_to(SRC)} imports {name}")
    assert not offenders, offenders


def test_finance_module_never_uses_float_arithmetic():
    tree = ast.parse((SRC / "finance" / "calculations.py").read_text(encoding="utf-8"))
    floats = [
        n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, float)
    ]
    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "float"
    ]
    assert not floats and not calls
