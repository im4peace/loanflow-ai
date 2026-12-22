import uuid

import streamlit as st

from loanflow.ui import components as cmp
from loanflow.ui import theme
from loanflow.ui.client import ApiClient, ApiError


def render(api: ApiClient, user: dict) -> None:
    theme.page_header(
        "Demo mode",
        "Ten reproducible synthetic scenarios. Pick one, submit, watch the agents, then review.",
    )
    data = api.demo_scenarios()
    if not data["enabled"]:
        st.warning("Demo scenarios are disabled on this server.")
        return
    if "app:create" not in user["capabilities"]:
        st.info(
            f"Sign in as a Loan Operations User to launch scenarios (you are {user['role_label']}). You can still browse the pages."
        )
    sc = data["scenarios"]
    pick = st.selectbox("Scenario", sc, format_func=lambda s: f"{s['number']}. {s['title']}")
    st.markdown(f'<div class="lf-card"><h4>{pick["title"]}</h4>{pick["description"]}<br>'
                f'<span class="lf-note">Expected outcome: <b>{theme.status_label(pick["expected_status"])}</b>'
                f'{" (" + pick["expected_reason"] + ")" if pick["expected_reason"] else ""}</span>'
                f'{"<br><span class=lf-note>Recovery: " + pick["resume_hint"] + "</span>" if pick["resume_hint"] else ""}</div>',
                unsafe_allow_html=True)  # fmt: skip
    can = "app:create" in user["capabilities"]
    c1, c2 = st.columns([1, 3])
    if c1.button("1. Submit scenario", type="primary", disabled=not can):
        try:
            res = api.create_application({"product_id": "PL-STD", "requested_amount": "100000.00", "tenor_months": 24,
                                          "scenario": pick["key"]}, uuid.uuid4().hex)  # fmt: skip
            st.session_state["demo_app"] = res["application"]["application_id"]
            st.session_state["last_app"] = st.session_state["demo_app"]
            st.session_state["tower_app"] = st.session_state["demo_app"]
            st.success(res["note"])
        except ApiError as exc:
            st.error(str(exc))
    aid = st.session_state.get("demo_app")
    if not aid:
        st.caption(
            "Flow: submit -> run workflow -> inspect assessment -> human review (Underwriting workbench) -> audit trail."
        )
        return
    app = api.application(aid)
    wf = api.workflow(aid)
    st.markdown(
        f"**Case** `{aid[:8]}` {theme.badge(app['status'])} &nbsp; stage: {wf['stage']}",
        unsafe_allow_html=True,
    )
    if c2.button(
        "2. Run workflow", disabled="app:run" not in user["capabilities"] or not wf["can_resume"]
    ):
        try:
            api.run_workflow(aid)
            st.rerun()
        except ApiError as exc:
            st.error(str(exc))
    st.markdown(cmp.stage_tracker(wf["pipeline"]), unsafe_allow_html=True)
    if app["status"] not in ("draft", "submitted"):
        asm = api.assessment(aid)
        items = cmp.reasons(asm, wf)
        if items:
            cmp.show_reasons(items)
        pol = asm.get("policy")
        if pol:
            st.caption(
                f"Policy `{pol['policy_version']}`: {len([f for f in pol['findings'] if f['passed']])} of {len(pol['findings'])} checks passed."
            )
    if wf["can_resume"] and app["status"] == "failed":
        st.info(
            "The case failed safely. Fix the cause (for example Integration monitoring -> bureau -> standard), then press Run workflow."
        )
    if app["status"] == "pending_human_review":
        st.markdown('<div class="lf-ok"><b>Next:</b> open <b>Underwriting workbench</b>, sign in as an Underwriter and record the decision.</div>',
                    unsafe_allow_html=True)  # fmt: skip
    st.caption(
        "Everything above is synthetic. Scenarios change only the simulated services for one synthetic applicant."
    )
