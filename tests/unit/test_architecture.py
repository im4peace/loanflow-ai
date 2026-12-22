"""Enforces architectural principle 1: domain logic is independent of LLM/IO layers."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "loanflow"
PURE_PACKAGES = ["domain", "finance", "policy", "synthetic"]
FORBIDDEN = {
    "loanflow.llm",
    "loanflow.workflow",
    "loanflow.orchestration",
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


def _violations(package_files, banned):
    out = []
    for f in package_files:
        for name in _imports(f):
            if any(name == b or name.startswith(b + ".") for b in banned):
                out.append(f"{f.relative_to(SRC)} imports {name}")
    return out


def test_llm_layer_is_independent_of_application_layers():
    banned = {"loanflow.agents", "loanflow.persistence", "loanflow.workflow",
              "loanflow.orchestration", "loanflow.domain", "sqlite3"}  # fmt: skip
    assert not _violations((SRC / "llm").rglob("*.py"), banned)


def test_persistence_does_not_depend_on_upper_layers():
    banned = {"loanflow.agents", "loanflow.workflow", "loanflow.orchestration", "loanflow.llm",
              "loanflow.policy", "loanflow.finance"}  # fmt: skip
    assert not _violations((SRC / "persistence").rglob("*.py"), banned)


def test_agents_cannot_touch_persistence_except_through_runner():
    files = [f for f in (SRC / "agents").rglob("*.py") if f.name != "runner.py"]
    banned = {"loanflow.persistence", "loanflow.workflow", "loanflow.orchestration", "sqlite3"}
    assert not _violations(files, banned)


def test_no_agent_module_reads_decision_services():
    """Agents must not even import the approval service or identity secrets."""
    for f in (SRC / "agents").rglob("*.py"):
        text = f.read_text(encoding="utf-8")
        assert "ApprovalService" not in text and "authenticate(" not in text, f.name


def test_only_approval_service_calls_apply_decision():
    callers = [
        f.relative_to(SRC).as_posix()
        for f in SRC.rglob("*.py")
        if ".apply_decision(" in f.read_text(encoding="utf-8")
    ]
    assert callers == ["workflow/approval.py"]


def test_third_party_tracing_defaults_off_in_a_clean_environment():
    import os
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if "LANGSMITH" not in k and "LANGCHAIN" not in k}
    code = "import os, loanflow.orchestration; print(os.environ['LANGSMITH_TRACING'])"
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert out.stdout.strip() == "false", out.stderr


def test_explicit_operator_opt_in_is_respected():
    import os
    import subprocess
    import sys

    env = {**os.environ, "LANGSMITH_TRACING": "true"}
    code = "import os, loanflow.orchestration; print(os.environ['LANGSMITH_TRACING'])"
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert out.stdout.strip() == "true"
