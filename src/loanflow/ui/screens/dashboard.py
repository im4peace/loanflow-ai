import pandas as pd
import streamlit as st

from loanflow.ui import charts, theme
from loanflow.ui.client import ApiClient


def render(api: ApiClient, user: dict) -> None:
    theme.page_header(
        "Executive dashboard", "Live view of the demo portfolio, computed from stored records."
    )
    m = api.metrics()
    k = m["kpis"]
    if k["total"] == 0:
        st.markdown('<div class="lf-card"><h4>No applications yet</h4>No demo data exists in this database. '
                    "Open <b>Demo mode</b> to run one of the ten scenarios, or start a "
                    "<b>Loan application</b>. Nothing on this page is pre-filled or simulated.</div>",
                    unsafe_allow_html=True)  # fmt: skip
    cards = [
        ("Total applications", k["total"], ""), ("In progress", k["in_progress"], "slate"),
        ("Pending human review", k["pending_human_review"], ""), ("Approved", k["approved"], "teal"),
        ("Policy ineligible", k["policy_ineligible"], "red"),
        ("Returned for information", k["returned_for_information"], "amber"),
        ("Failed", k["failed"], "red"), ("Declined by a human", k["declined"], "red"),
    ]  # fmt: skip
    for row in (cards[:4], cards[4:]):
        cols = st.columns(4)
        for col, (label, val, tone) in zip(cols, row, strict=True):
            col.markdown(theme.kpi(label, val, tone), unsafe_allow_html=True)
        st.write("")

    p = m["processing"]
    c1, c2, c3 = st.columns(3)
    c1.markdown(theme.kpi("Avg processing time", "n/a" if p["avg_seconds"] is None else f"{p['avg_seconds']} s",
                          "slate", p["basis"]), unsafe_allow_html=True)  # fmt: skip
    c2.markdown(theme.kpi("Slowest case", "n/a" if p["max_seconds"] is None else f"{p['max_seconds']} s", "slate"),
                unsafe_allow_html=True)  # fmt: skip
    ex = m["agent_executions"]
    c3.markdown(theme.kpi("Agent runs (ok / failed)", f"{ex['succeeded']} / {ex['failed']}", "teal" if not ex["failed"] else "amber"),
                unsafe_allow_html=True)  # fmt: skip
    st.caption(f"Processing time basis: {p['basis']}. {m['note']}")

    left, right = st.columns(2)
    with left:
        st.subheader("Status breakdown")
        ch = charts.status_chart(m["status_distribution"])
        st.altair_chart(ch, width="stretch") if ch else st.info("No data yet.")
        st.subheader("Application funnel")
        ch = charts.funnel_chart(m["funnel"])
        st.altair_chart(ch, width="stretch") if ch else st.info("No data yet.")
    with right:
        st.subheader("Processing duration per application")
        ch = charts.duration_chart(p["per_application"])
        st.altair_chart(ch, width="stretch") if ch else st.info("No measured applications yet.")
        st.subheader("Agent execution results")
        ch = charts.agent_chart(ex["by_agent"])
        st.altair_chart(ch, width="stretch") if ch else st.info("No agent executions yet.")

    a, b = st.columns([3, 2])
    with a:
        st.subheader("Simulated integration health")
        rows = "".join(
            f"<tr><td>{i['label']}</td><td>{theme.badge(i['breaker'])}</td><td>{i['calls']}</td>"
            f"<td>{'-' if i['availability_pct'] is None else str(i['availability_pct']) + '%'}</td></tr>"
            for i in m["integrations"]
        )
        st.markdown(
            '<div class="lf-card"><table style="width:100%;font-size:.88rem"><tr style="text-align:left;'
            'color:#5B6B82"><th>Integration (SIMULATED)</th><th>Breaker</th><th>Calls</th>'
            f"<th>Success rate</th></tr>{rows}</table></div>", unsafe_allow_html=True)  # fmt: skip
    with b:
        st.subheader("Recent activity")
        if m["recent_activity"]:
            df = pd.DataFrame(m["recent_activity"])[["timestamp", "event_type", "actor_id"]]
            df["timestamp"] = df["timestamp"].str[:19].str.replace("T", " ")
            st.dataframe(df, hide_index=True, width="stretch")
        else:
            st.info(
                "Recent activity is shown to audit-capable roles."
                if user["role"] not in ("auditor", "administrator")
                else "No activity yet."
            )
