"""Phase 4 structural guarantees: who may mint a human identity, who may decide, who may reach SQL."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "loanflow"


def _calls(path: Path, attr: str) -> bool:
    return any(
        isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == attr
        for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
    )


def _imports(path: Path) -> set[str]:
    out: set[str] = set()
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Import):
            out.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            out.add(n.module)
    return out


def test_only_auth_service_mints_principals_from_authenticated_users():
    offenders = [
        str(f.relative_to(SRC))
        for f in SRC.rglob("*.py")
        if _calls(f, "issue_from_authenticated")
        and f.relative_to(SRC).as_posix() != "auth/service.py"
    ]
    assert not offenders, offenders


def test_api_layer_cannot_apply_decisions_or_transition_state_directly():
    for f in (SRC / "api").rglob("*.py"):
        assert not _calls(f, "apply_decision"), f
        assert not _calls(f, "transition"), f
        assert not _calls(f, "issue_from_authenticated"), f


def test_api_layer_never_imports_sqlite_or_network_clients():
    for f in (SRC / "api").rglob("*.py"):
        bad = {
            m for m in _imports(f) if m.split(".")[0] in {"sqlite3", "requests", "httpx", "urllib3"}
        }
        assert not bad, (f, bad)


def test_ui_layer_talks_only_through_the_api_client():
    ui = SRC / "ui"
    for f in ui.rglob("*.py"):
        bad = {
            m
            for m in _imports(f)
            if m.startswith(("loanflow.persistence", "loanflow.workflow", "loanflow.orchestration",
                             "loanflow.agents", "loanflow.integrations", "sqlite3", "loanflow.auth"))
        }  # fmt: skip
        assert not bad, (f.name, bad)


def test_administrator_holds_no_decision_capability():
    from loanflow.api.deps import CAPS

    for role, caps in CAPS.items():
        decides = {c for c in caps if c.startswith("decide:")}
        if role in {"administrator", "loan_operations", "auditor"}:
            assert not decides, role
    assert "decide:approve" not in CAPS["risk_reviewer"]


def test_login_events_never_carry_raw_credentials():
    text = (SRC / "auth" / "service.py").read_text(encoding="utf-8")
    assert "password" not in text.split("LOGIN_FAILED")[1].split("raise AuthError")[0]
