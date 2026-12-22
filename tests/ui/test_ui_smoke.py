"""UI smoke tests: every screen renders against the REAL API app (in-process), for several roles.

Streamlit's AppTest executes the screen code; HTTP is routed into FastAPI's TestClient, so the UI is
exercised through the same REST surface a browser session uses. No sockets, no external services."""

import pytest

pytest.importorskip("streamlit")
from fastapi.testclient import TestClient  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

from loanflow.ui import charts, theme  # noqa: E402
from loanflow.ui.client import (  # noqa: E402
    ApiClient,
    ApiError,
    SessionExpiredError,
    UnreachableError,
)
from tests.api.conftest import PW  # noqa: E402

SCREENS = ["dashboard", "application", "pipeline", "control_tower", "workbench",
           "integrations", "audit", "evaluation", "demo"]  # fmt: skip


def _script(screen: str, api, user):
    import importlib

    importlib.import_module(f"loanflow.ui.screens.{screen}").render(api, user)


def _api_for(client: TestClient, username: str) -> tuple[ApiClient, dict]:
    api = ApiClient("http://testserver/api/v1", session=client)
    out = api.login(username, PW)
    return api, out["user"]


@pytest.fixture()
def seeded(client):
    ops, _ = _api_for(client, "ops1")
    ids = {}
    for key in ("eligible", "high-debt"):
        r = ops.create_application({"product_id": "PL-STD", "requested_amount": "100000.00",
                                    "tenor_months": 24, "scenario": key}, f"k-{key}-12345678")  # fmt: skip
        ids[key] = r["application"]["application_id"]
        ops.run_workflow(ids[key])
    return ids


@pytest.mark.parametrize("screen", SCREENS)
@pytest.mark.parametrize("username", ["ops1", "uw1", "aud1"])
def test_every_screen_renders_for_every_role(client, seeded, screen, username):
    api, user = _api_for(client, username)
    at = AppTest.from_function(_script, args=(screen, api, user), default_timeout=30).run()
    assert not at.exception, [e.value for e in at.exception]


@pytest.mark.parametrize("screen", SCREENS)
def test_every_screen_handles_an_empty_system(client, screen):
    api, user = _api_for(client, "adm1")
    at = AppTest.from_function(_script, args=(screen, api, user), default_timeout=30).run()
    assert not at.exception, [e.value for e in at.exception]


def test_dashboard_shows_measured_numbers_only(client, seeded):
    api, user = _api_for(client, "aud1")
    at = AppTest.from_function(_script, args=("dashboard", api, user), default_timeout=30).run()
    html = " ".join(m.value for m in at.markdown)
    assert "Total applications" in html and ">2<" in html
    m = api.metrics()
    assert m["kpis"]["total"] == 2 and m["kpis"]["policy_ineligible"] == 1


def test_workbench_decision_form_offers_only_permitted_actions(client, seeded):
    for username, expect_approve in (("uw1", True), ("risk1", False)):
        api, user = _api_for(client, username)
        at = AppTest.from_function(_script, args=("workbench", api, user), default_timeout=30).run()
        radios = [r for r in at.radio if r.label == "Decision"]
        assert radios, "decision form missing"
        options = list(radios[0].options)
        assert ("Approve" in options) is expect_approve
        assert "Reject" in options and "Return for information" in options


def test_workbench_is_read_only_for_admin_and_auditor(client, seeded):
    for username in ("adm1", "aud1"):
        api, user = _api_for(client, username)
        at = AppTest.from_function(_script, args=("workbench", api, user), default_timeout=30).run()
        assert not [r for r in at.radio if r.label == "Decision"]
        assert "cannot record decisions" in " ".join(m.value for m in at.markdown)


def test_workbench_submits_decision_with_session_identity(client, seeded):
    api, user = _api_for(client, "uw1")
    at = AppTest.from_function(_script, args=("workbench", api, user), default_timeout=30).run()
    at.text_area[0].set_value("Reviewed evidence and policy findings.")
    at.checkbox[0].check()
    next(b for b in at.button if b.label == "Record decision").click()
    at.run()
    assert not at.exception
    decided = [d for aid in seeded.values() for d in api.decisions(aid)]
    assert len(decided) == 1 and decided[0]["decided_by"] == user["display_name"]


def test_demo_page_launches_a_scenario(client):
    api, user = _api_for(client, "ops1")
    at = AppTest.from_function(_script, args=("demo", api, user), default_timeout=30).run()
    next(b for b in at.button if "Submit scenario" in b.label).click()
    at.run()
    assert not at.exception
    assert api.applications()["total"] == 1


def test_application_form_submits_and_tracks(client):
    api, user = _api_for(client, "ops1")
    at = AppTest.from_function(_script, args=("application", api, user), default_timeout=30).run()
    next(b for b in at.button if b.label == "Submit application").click()
    at.run()
    assert not at.exception
    assert api.applications()["total"] == 1


def test_pages_degrade_for_unauthorised_roles(client):
    api, user = _api_for(client, "ops1")
    at = AppTest.from_function(_script, args=("audit", api, user), default_timeout=30).run()
    assert any("cannot read the audit log" in w.value for w in at.warning)


# ---------------------------------------------------------------- client + chart transformations
def test_client_error_mapping(client):
    api = ApiClient("http://testserver/api/v1", session=client)
    with pytest.raises(ApiError) as e:
        api.login("nobody", "wrong-password-123")
    assert e.value.status == 401 and e.value.correlation_id
    api.login("ops1", PW)
    api.logout()
    api.token = "lf_" + "z" * 43
    with pytest.raises(SessionExpiredError):
        api.me()


def test_client_unreachable():
    class Dead:
        def request(self, *a, **k):
            raise ConnectionError("refused")

    with pytest.raises(UnreachableError):
        ApiClient("http://127.0.0.1:9/api/v1", session=Dead()).health()


def test_chart_data_transformations():
    assert charts.status_chart({}) is None and charts.funnel_chart([]) is None
    assert charts.duration_chart([]) is None and charts.agent_chart({}) is None
    df = charts.status_distribution_df({"approved": 2, "failed": 0, "policy_ineligible": 1})
    assert list(df["label"]) == ["Approved", "Policy ineligible"] and list(df["count"]) == [2, 1]
    assert charts.status_chart({"approved": 2}) is not None
    assert charts.funnel_chart([{"stage": "a", "count": 1}]) is not None
    assert charts.duration_chart([{"application_id": "abcdef123456", "seconds": 0.2}]) is not None
    assert charts.agent_chart({"underwriting": {"succeeded": 3}}) is not None


def test_theme_helpers_escape_and_format():
    assert "&lt;script&gt;" in theme.kpi("<script>", "<b>")
    assert theme.aed("1234.5") == "AED 1,234.50" and theme.aed(None) == "-"
    assert theme.ratio_pct("0.2761") == "27.6%" and theme.ratio_pct("x") == "-"
    assert "Pending human review" in theme.badge("pending_human_review")
    assert theme.status_label("weird_state") == "Weird State"


def test_application_pipeline_and_stage_html(client, seeded):
    from loanflow.ui import components as cmp

    api, _ = _api_for(client, "uw1")
    wf = api.workflow(seeded["eligible"])
    html = cmp.stage_tracker(wf["pipeline"])
    assert "Runs in parallel" in html and "Awaiting human" in html
    assert cmp.timeline([]) == "<i>No events.</i>"
    assert "&lt;" in cmp.timeline([{"sequence": 1, "timestamp": "2026-01-01T00:00:00", "actor_type": "x",
                                    "actor_id": "y", "summary": "<img>"}])  # fmt: skip
    asm = api.assessment(seeded["high-debt"])
    kinds = [k for k, _ in cmp.reasons(asm, api.workflow(seeded["high-debt"]))]
    assert "block" in kinds


# ---------------------------------------------------------------- entry point (login + navigation)
APP_FILE = str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src/loanflow/ui/app.py")


def test_entry_point_shows_login_then_signs_in(client):
    api = ApiClient("http://testserver/api/v1", session=client)
    at = AppTest.from_file(APP_FILE, default_timeout=30)
    at.session_state["api"] = api
    at.run()
    assert not at.exception and at.text_input[0].label == "Username"
    at.text_input[0].set_value("ops1")
    at.text_input[1].set_value("wrong-password-123")
    at.button[0].click()
    at.run()
    assert any("Invalid username or password" in e.value for e in at.error)
    at.text_input[1].set_value(PW)
    at.button[0].click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["user"]["role"] == "loan_operations"
    assert any("Executive dashboard" in t.value for t in at.title)


def test_pipeline_opens_case_detail(client, seeded):
    api, user = _api_for(client, "uw1")
    at = AppTest.from_function(_script, args=("pipeline", api, user), default_timeout=30).run()
    box = next(s for s in at.selectbox if s.label == "Open case detail")
    box.select_index(0)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Case detail" in s.value for s in at.subheader)
    at.multiselect[0].select("failed")
    at.run()
    assert not at.exception
    assert any("No applications match" in i.value for i in at.info)
