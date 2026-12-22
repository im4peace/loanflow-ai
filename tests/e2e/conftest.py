"""Browser-level end-to-end fixtures: a REAL API server and a REAL Streamlit server on loopback,
a throw-away database and random demo passwords, driven by a real Chromium/Chrome via Playwright.

Skipped when Playwright or a browser is unavailable, unless LOANFLOW_REQUIRE_E2E=1 (CI sets it), in
which case a missing browser is a hard failure. Nothing here listens on a non-loopback interface.
"""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
import requests

from tests.api.conftest import heldout_report  # noqa: F401  (a real, measured mock run; fixture reuse)

ROOT = Path(__file__).resolve().parents[2]
REQUIRE = os.environ.get("LOANFLOW_REQUIRE_E2E") == "1"
PW = "E2e-Passw0rd-Local-Only"
USERS = {"e2e.ops": "loan_operations", "e2e.uw": "credit_underwriter", "e2e.risk": "risk_reviewer",
         "e2e.aud": "auditor", "e2e.adm": "administrator"}  # fmt: skip

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None


def _skip_or_fail(reason: str):
    if REQUIRE:
        pytest.fail(reason)
    pytest.skip(reason)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait(url: str, proc: subprocess.Popen, seconds: int = 90) -> None:
    end = time.time() + seconds
    while time.time() < end:
        if proc.poll() is not None:
            raise RuntimeError(f"server exited early: {url}")
        try:
            if requests.get(url, timeout=2).status_code < 500:
                return
        except requests.RequestException:
            time.sleep(0.5)
    raise TimeoutError(url)


@pytest.fixture(scope="session")
def stack(tmp_path_factory, heldout_report):  # noqa: F811
    if sync_playwright is None:
        _skip_or_fail("playwright is not installed (pip install -e .[e2e])")
    local = tmp_path_factory.mktemp("e2e-local")
    env = {**os.environ, "LOANFLOW_LOCAL_DIR": str(local), "LOANFLOW_AUDIT_CHECKPOINT_KEY": "e2e-checkpoint-key-not-a-secret",
           "PYTHONPATH": str(ROOT / "src"), "LOANFLOW_LLM_PROVIDER": "mock"}  # fmt: skip
    env.pop("LLM_API_KEY", None)
    os.environ.update({k: env[k] for k in ("LOANFLOW_LOCAL_DIR", "LOANFLOW_AUDIT_CHECKPOINT_KEY")})
    from loanflow.api.app import build_state
    from loanflow.api.server import config_from_env
    from loanflow.workflow.identity import SYSTEM

    state = build_state(config_from_env(dict(env)))
    for name, role in USERS.items():
        state.auth.create_user(name, name.split(".")[1].title(), role, PW)
    state.governance.record_run(
        heldout_report, SYSTEM
    )  # a real measured mock run for the dashboard
    state.svc.repos.db.close()
    api_port, ui_port = _free_port(), _free_port()
    api = subprocess.Popen(
        [sys.executable, "-m", "loanflow.api.server", "--port", str(api_port)],
        env=env,
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    ui = None
    try:
        _wait(f"http://127.0.0.1:{api_port}/api/v1/health", api)
        ui_env = {**env, "LOANFLOW_API_URL": f"http://127.0.0.1:{api_port}/api/v1"}
        ui = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(ROOT / "src/loanflow/ui/app.py"), "--server.port", str(ui_port),
                               "--server.address", "127.0.0.1", "--server.headless", "true", "--browser.gatherUsageStats", "false"],
                              env=ui_env, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
        _wait(f"http://127.0.0.1:{ui_port}/_stcore/health", ui)
        yield {
            "ui": f"http://127.0.0.1:{ui_port}",
            "api": f"http://127.0.0.1:{api_port}/api/v1",
            "local": local,
        }
    finally:
        for p in (ui, api):
            if p and p.poll() is None:
                p.terminate()
                try:
                    p.wait(10)
                except subprocess.TimeoutExpired:
                    p.kill()


@pytest.fixture(scope="session")
def browser():
    if sync_playwright is None:
        _skip_or_fail("playwright is not installed")
    with sync_playwright() as pw:
        for kw in ({}, {"channel": "chrome"}, {"channel": "msedge"}):
            try:
                b = pw.chromium.launch(**kw)
                break
            except Exception:  # noqa: BLE001
                b = None
        if b is None:
            _skip_or_fail("no Chromium/Chrome/Edge browser available (playwright install chromium)")
        yield b
        b.close()


@pytest.fixture()
def page(browser, stack):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    pg = ctx.new_page()
    pg.set_default_timeout(45_000)
    yield pg
    ctx.close()


def login(page, ui: str, user: str, password: str = PW):
    page.goto(ui)
    page.get_by_role("textbox", name="Username").fill(user)
    page.get_by_role("textbox", name="Password").fill(password)
    page.get_by_role("button", name="Sign in").click()


def goto(page, title: str):
    page.get_by_role("link", name=title).first.click()
    page.get_by_role("heading", name=title).first.wait_for()
