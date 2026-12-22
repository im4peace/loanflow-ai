"""LoanFlow AI - Streamlit entry point. Talks to the REST API only (see client.py)."""

import contextlib
from pathlib import Path

import streamlit as st

from loanflow.ui import theme
from loanflow.ui.client import ApiClient, ApiError, SessionExpiredError, UnreachableError
from loanflow.ui.screens import (
    application,
    audit,
    control_tower,
    dashboard,
    demo,
    evaluation,
    integrations,
    pipeline,
    workbench,
)

ASSETS = Path(__file__).parent / "assets"
PAGES = [
    ("Executive dashboard", dashboard, "dashboard", ":material/monitoring:"),
    ("Loan application", application, "application", ":material/edit_document:"),
    ("Application pipeline", pipeline, "pipeline", ":material/view_kanban:"),
    ("Agent control tower", control_tower, "tower", ":material/account_tree:"),
    ("Underwriting workbench", workbench, "workbench", ":material/gavel:"),
    ("Integration monitoring", integrations, "integrations", ":material/hub:"),
    ("Audit & governance", audit, "audit", ":material/policy:"),
    ("Evaluation center", evaluation, "evaluation", ":material/fact_check:"),
    ("Demo mode", demo, "demo", ":material/play_circle:"),
]


def _client() -> ApiClient:
    if "api" not in st.session_state:
        st.session_state["api"] = ApiClient()
    return st.session_state["api"]


def _login(api: ApiClient) -> None:
    left, mid, right = st.columns([1, 1.2, 1])
    with mid:
        st.markdown(f'<div style="margin-top:3rem">{theme.LOGO}</div>', unsafe_allow_html=True)
        st.title("LoanFlow AI")
        st.caption("Multi-agent loan origination - governed, auditable, human-decided.")
        theme.banner(
            "Local demonstration. Sign in with a demo account from data/local/demo_credentials.txt."
        )
        with st.form("login"):
            u = st.text_input("Username", autocomplete="username")
            p = st.text_input("Password", type="password", autocomplete="current-password")
            go = st.form_submit_button("Sign in", type="primary")
        if go:
            try:
                out = api.login(u, p)
                st.session_state["user"] = out["user"]
                st.rerun()
            except SessionExpiredError:
                st.error("Invalid username or password.")
            except ApiError as exc:
                st.error(
                    "Too many failed attempts. Wait and try again."
                    if exc.status == 429
                    else "Invalid username or password."
                    if exc.status == 401
                    else str(exc)
                )
        st.caption(
            "Demo authentication only: see docs/AUTHENTICATION_AND_RBAC.md for limits and the enterprise SSO path."
        )


def _wrap(module, api: ApiClient, user: dict):
    def run():
        try:
            module.render(api, user)
        except SessionExpiredError:
            st.session_state.pop("user", None)
            api.token = None
            st.warning("Your session expired. Please sign in again.")
            st.rerun()
        except UnreachableError as exc:
            st.error(f"{exc}. Start the API: python scripts/launch_demo.py")
        except ApiError as exc:
            st.error(str(exc))

    return run


def main() -> None:
    st.set_page_config(
        page_title="LoanFlow AI", page_icon=":material/account_balance:", layout="wide"
    )
    theme.inject()
    api = _client()
    user = st.session_state.get("user")
    if not user or not api.token:
        _login(api)
        return
    st.logo(str(ASSETS / "logo.svg"), icon_image=str(ASSETS / "logo_icon.svg"), size="large")
    pages = [st.Page(_wrap(m, api, user), title=t, url_path=u, icon=i, default=(n == 0))
             for n, (t, m, u, i) in enumerate(PAGES)]  # fmt: skip
    nav = st.navigation(pages)
    with st.sidebar:
        st.divider()
        st.markdown(f"**{user['display_name']}**  \n{user['role_label']}")
        if st.button("Sign out", width="stretch"):
            with contextlib.suppress(ApiError):
                api.logout()
            st.session_state.clear()
            st.rerun()
        st.caption("Synthetic data - simulated integrations")
    nav.run()


main()
