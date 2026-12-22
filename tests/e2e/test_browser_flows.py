"""Browser-level end-to-end tests against the real API and Streamlit servers (loopback only)."""

import re

from playwright.sync_api import expect

from tests.e2e.conftest import PW, goto, login


def _submit_and_run(page, ui):
    """Loan application submission + workflow execution through the real forms."""
    login(page, ui, "e2e.ops")
    goto(page, "Loan application")
    page.get_by_role("button", name="Submit application").click()
    expect(
        page.get_by_text(re.compile("Application .* submitted|submitted", re.I)).first
    ).to_be_visible()
    page.get_by_role("button", name=re.compile("Run workflow", re.I)).first.click()
    expect(page.get_by_text(re.compile("Pending human review", re.I)).first).to_be_visible()


def test_login_failure_login_and_logout(page, stack):
    ui = stack["ui"]
    login(page, ui, "e2e.ops", "wrong-password-123")
    expect(page.get_by_text("Invalid username or password.")).to_be_visible()
    login(page, ui, "e2e.ops")
    expect(page.get_by_role("heading", name="Executive dashboard")).to_be_visible()
    expect(page.get_by_text("Loan Operations User").first).to_be_visible()
    page.get_by_role("button", name="Sign out").click()
    expect(page.get_by_role("button", name="Sign in")).to_be_visible()
    page.reload()  # the session is gone for good
    expect(page.get_by_role("button", name="Sign in")).to_be_visible()


def test_submission_workflow_tower_and_authorised_decision(page, stack):
    ui = stack["ui"]
    _submit_and_run(page, ui)
    goto(page, "Agent control tower")
    expect(page.get_by_text("deterministic MOCK provider").first).to_be_visible()
    expect(page.get_by_text("Agent executions")).to_be_visible()
    page.get_by_role("button", name="Sign out").click()

    login(page, ui, "e2e.uw")  # an authorised reviewer
    goto(page, "Underwriting workbench")
    expect(
        page.get_by_text(re.compile("signed in as .*Credit Underwriter", re.I)).first
    ).to_be_visible()
    page.get_by_label(re.compile("Reason", re.I)).fill(
        "Reviewed the evidence; affordability and policy checks pass."
    )
    page.get_by_text("I have reviewed the evidence above").click()
    page.get_by_role("button", name="Record decision").click()
    expect(page.get_by_text("Decision recorded").first).to_be_visible()
    expect(page.get_by_text("Underwriter").first).to_be_visible()  # identity came from the session
    expect(page.get_by_text("No booking or disbursement exists").first).to_be_visible()


def test_unauthorised_roles_cannot_decide(page, stack):
    ui = stack["ui"]
    _submit_and_run(page, ui)
    page.get_by_role("button", name="Sign out").click()
    for user, expected in (
        ("e2e.adm", "cannot record decisions"),
        ("e2e.aud", "cannot record decisions"),
    ):
        login(page, ui, user)
        goto(page, "Underwriting workbench")
        expect(page.get_by_text(re.compile(expected)).first).to_be_visible()
        expect(page.get_by_role("button", name="Record decision")).to_have_count(0)
        page.get_by_role("button", name="Sign out").click()
    login(page, ui, "e2e.risk")  # a risk reviewer may reject or return but never approve
    goto(page, "Underwriting workbench")
    expect(page.get_by_text("cannot approve it").first).to_be_visible()
    expect(page.get_by_text("Approve", exact=True)).to_have_count(0)


def test_audit_verification(page, stack):
    login(page, stack["ui"], "e2e.aud")
    goto(page, "Audit & governance")
    page.get_by_role("button", name=re.compile("Verify hash chain", re.I)).click()
    expect(page.get_by_text("Hash chain: intact")).to_be_visible()
    expect(page.get_by_text(re.compile("same (machine|host)", re.I)).first).to_be_visible()


def test_evaluation_dashboard_shows_measured_results_only(page, stack):
    login(page, stack["ui"], "e2e.aud")
    goto(page, "Evaluation center")
    expect(page.get_by_text("No language model was involved").first).to_be_visible()
    expect(page.get_by_text("Not evaluated").first).to_be_visible()  # external model evaluation
    expect(page.get_by_text("Metrics against acceptance thresholds")).to_be_visible()
    # (the metrics grid is canvas-rendered, so assert on DOM text: KPI tiles and the definitions expander)
    expect(page.locator(".lf-kpi", has_text="Overall gate result")).to_contain_text(
        "FAIL"
    )  # failure is not hidden
    page.get_by_text("How each metric is scored").click()
    expect(page.get_by_text("Prompt-injection detection (flagging)").first).to_be_visible()
    expect(
        page.get_by_text(re.compile("Detection is a regex table")).first
    ).to_be_visible()  # limitation shown
    page.get_by_role("button", name="Sign out").click()
    login(page, stack["ui"], "e2e.ops")
    goto(page, "Evaluation center")
    expect(page.get_by_text("does not include access")).to_be_visible()


def test_api_rejects_forged_and_replayed_tokens_behind_the_ui(stack):
    import requests

    api = stack["api"]
    t = requests.post(
        f"{api}/auth/login", json={"username": "e2e.uw", "password": PW}, timeout=10
    ).json()["access_token"]
    assert (
        requests.get(
            f"{api}/evaluations", headers={"Authorization": f"Bearer {t}"}, timeout=10
        ).status_code
        == 200
    )
    requests.post(f"{api}/auth/logout", headers={"Authorization": f"Bearer {t}"}, timeout=10)
    assert (
        requests.get(
            f"{api}/evaluations", headers={"Authorization": f"Bearer {t}"}, timeout=10
        ).status_code
        == 401
    )  # replay
    assert (
        requests.get(
            f"{api}/evaluations", headers={"Authorization": "Bearer lf_forged"}, timeout=10
        ).status_code
        == 401
    )
