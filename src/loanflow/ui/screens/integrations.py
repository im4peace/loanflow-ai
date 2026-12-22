import pandas as pd
import streamlit as st

from loanflow.ui import theme
from loanflow.ui.client import ApiClient, ApiError


def render(api: ApiClient, user: dict) -> None:
    theme.page_header(
        "Integration monitoring",
        "Simulated identity, screening, bureau, income and read-only core banking.",
    )
    st.markdown('<div class="lf-warn"><b>Every integration here is a deterministic SIMULATION.</b> No live bank, bureau, '
                "identity or screening system is contacted. Controlled failure modes exist so recovery can be demonstrated.</div>",
                unsafe_allow_html=True)  # fmt: skip
    st.write("")
    stat = api.integration_status()
    cols = st.columns(len(stat["integrations"]))
    for col, i in zip(cols, stat["integrations"], strict=True):
        with col:
            rate = "-" if i.get("availability_pct") is None else f"{i['availability_pct']}%"
            badge = (
                theme.badge(i["breaker_state"])
                if i["breaker_state"] != "n/a"
                else "<span class='lf-note'>read-only</span>"
            )
            if i.get("calls") is not None:
                detail = (
                    f"Calls: {i['calls']} - success {rate}<br>Last: {i.get('last_status') or '-'}"
                )
            else:
                detail = "Lookups only; no booking exists."
            st.markdown(f'<div class="lf-card"><h4>{i["label"]}</h4>{badge}'
                        f"<div class='lf-note' style='margin-top:.4rem'>{detail}</div></div>", unsafe_allow_html=True)  # fmt: skip
    live = [i for i in stat["integrations"] if i["key"] != "core_banking"]
    with st.expander("Configuration (timeouts, retries, scenarios)"):
        st.dataframe(pd.DataFrame([{"Integration": i["label"], "Default scenario": i["default_scenario"],
                                    "Timeout (s)": i["timeout_s"], "Max retries": i["max_retries"],
                                    "Scenarios": ", ".join(i["available_scenarios"])} for i in live]),
                     hide_index=True, width="stretch")  # fmt: skip
    st.subheader("Call history")
    c1, c2 = st.columns([2, 1])
    adapter = c1.selectbox("Integration", ["All"] + [i["name"] for i in live])
    page = int(c2.number_input("Page", min_value=1, value=1))
    calls = api.integration_calls(
        adapter=None if adapter == "All" else adapter, page=page, page_size=15
    )
    if calls["items"]:
        df = pd.DataFrame([{
            "Time": c["created_at"][11:19], "Integration": c["adapter"], "Application": c["application_id"][:8],
            "Scenario": c["scenario"], "Result": c["status"], "Code": c["response_code"], "Retries": c["retry_count"],
            "Duration (ms)": c["duration_ms"], "Failure": c["failure_reason"] or "", "Correlation": c["correlation_id"][:12],
        } for c in calls["items"]])  # fmt: skip
        st.dataframe(df, hide_index=True, width="stretch")
        st.caption(f"{calls['total']} call(s). Response codes mirror the simulated outcome (200 ok, 502 invalid response, "
                   "503 unavailable/circuit open, 504 timeout).")  # fmt: skip
    else:
        st.info("No integration calls recorded yet.")

    st.subheader("Controlled demo scenarios")
    if "sim:configure" not in user["capabilities"]:
        st.caption(f"Your role ({user['role_label']}) cannot change simulation behaviour.")
        return
    st.caption("Switch an integration's behaviour for ALL new calls, then run or resume a workflow. Choosing a scenario "
               "also resets that integration's circuit breaker and clears any per-applicant overrides.")  # fmt: skip
    a, b, c = st.columns([2, 2, 1])
    key = a.selectbox(
        "Integration to configure",
        [i["key"] for i in live],
        format_func=lambda k: next(i["label"] for i in live if i["key"] == k),
    )
    cur = next(i for i in live if i["key"] == key)
    scen = b.selectbox(
        "Behaviour",
        cur["available_scenarios"],
        index=cur["available_scenarios"].index(cur["default_scenario"]),
    )
    if c.button("Apply", type="primary"):
        try:
            api.set_scenario(key, scen)
            st.success(f"{cur['label']} now simulates '{scen}'.")
            st.rerun()
        except ApiError as exc:
            st.error(str(exc))
