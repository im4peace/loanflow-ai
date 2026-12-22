from datetime import date

import pandas as pd
import streamlit as st

from loanflow.ui import components as cmp
from loanflow.ui import theme
from loanflow.ui.client import ApiClient, ApiError

STATUSES = ["draft", "submitted", "validating", "assessment_in_progress", "pending_underwriting",
            "pending_human_review", "approved", "rejected", "policy_ineligible",
            "returned_for_information", "failed"]  # fmt: skip


def _style(df: pd.DataFrame):
    def paint(v: str) -> str:
        key = next((k for k, (lbl, *_x) in theme.STATUS.items() if lbl == v), "")
        _, fg, bg = theme.STATUS.get(key, ("", "#334155", "#EEF2F7"))
        return f"color:{fg};background-color:{bg};font-weight:600"

    return df.style.map(paint, subset=["Status"])


def render(api: ApiClient, user: dict) -> None:
    theme.page_header(
        "Application pipeline",
        "Search, filter and inspect every application you are allowed to see.",
    )
    with st.container(border=True):
        c1, c2, c3 = st.columns([2, 2, 2])
        q = c1.text_input("Search (id, applicant, SYN- reference)", max_chars=60)
        status = c2.multiselect("Status", STATUSES, format_func=theme.status_label)
        prods = [p["product_id"] for p in api.products()]
        product = c3.selectbox("Product", ["All"] + prods)
        c4, c5, c6 = st.columns([2, 2, 1])
        rng = c4.date_input("Submitted between", value=(), max_value=date.today())
        size = c5.selectbox("Rows per page", [10, 20, 50], index=1)
        page = int(c6.number_input("Page", min_value=1, value=1, step=1))
    filters = {"q": q, "status": status or None, "page": page, "page_size": size,
               "product_id": None if product == "All" else product}  # fmt: skip
    if len(rng) == 2:
        filters["date_from"], filters["date_to"] = rng[0].isoformat(), rng[1].isoformat()
    res = api.applications(**filters)
    st.caption(
        f"{res['total']} application(s) - page {res['page']} of {max(1, -(-res['total'] // res['page_size']))}"
    )
    if not res["items"]:
        st.info(
            "No applications match these filters."
            if res["total"] == 0 and (q or status)
            else "No applications yet. Create one under Loan application or Demo mode."
        )
        return
    df = pd.DataFrame([{
        "Application": a["application_id"][:8], "Applicant": a["applicant_name"], "Ref": a["applicant_ref"],
        "Product": a["product_id"], "Amount (AED)": a["requested_amount"], "Tenor": a["tenor_months"],
        "Status": theme.status_label(a["status"]), "Submitted": a["submitted_at"][:16].replace("T", " "),
    } for a in res["items"]])  # fmt: skip
    st.dataframe(_style(df), hide_index=True, width="stretch")
    ids = {
        f"{a['applicant_name']} - {a['application_id'][:8]}": a["application_id"]
        for a in res["items"]
    }
    pick = st.selectbox(
        "Open case detail", list(ids), index=None, placeholder="Choose a case to inspect"
    )
    if pick:
        st.session_state["detail"] = ids[pick]
    aid = ids.get(pick) if pick else None
    if not aid:
        st.caption("Choose a case above to open its detail.")
        return
    st.divider()
    try:
        _detail(api, user, aid)
    except ApiError as exc:
        st.error(str(exc))


def _detail(api: ApiClient, user: dict, aid: str) -> None:
    app, wf = api.application(aid), api.workflow(aid)
    st.subheader("Case detail")
    st.markdown(f"`{aid}` &nbsp; {theme.badge(app['status'])}", unsafe_allow_html=True)
    st.caption(
        f"{app['applicant_name']} - {app['product_id']} - {theme.aed(app['requested_amount'])} / {app['tenor_months']} months"
    )
    st.markdown(cmp.stage_tracker(wf["pipeline"]), unsafe_allow_html=True)
    asm = api.assessment(aid) if app["status"] != "draft" else None
    items = cmp.reasons(asm, wf)
    if items:
        st.markdown("**Reasons for referral, block or failure**")
        cmp.show_reasons(items)
    if wf["can_resume"] and "app:run" in user["capabilities"]:
        if st.button("Resume workflow", type="primary", key=f"resume-{aid}"):
            try:
                api.run_workflow(aid)
                st.rerun()
            except ApiError as exc:
                st.error(str(exc))
    elif wf["can_resume"]:
        st.caption("Your role cannot resume workflows.")
    else:
        st.caption(
            "Resume is unavailable: this state does not allow it (the server enforces the state machine)."
        )
    t1, t2, t3 = st.tabs(["State & event timeline", "Documents", "Human decisions"])
    with t1:
        st.markdown(cmp.timeline(api.timeline(aid)), unsafe_allow_html=True)
    with t2:
        docs = api.documents(aid)
        st.dataframe(pd.DataFrame(docs), hide_index=True, width="stretch") if docs else st.caption(
            "No documents."
        )
    with t3:
        decs = api.decisions(aid)
        if not decs:
            st.caption("No human decision recorded.")
        for d in decs:
            st.markdown(
                f"**{d['outcome']}** by **{d['decided_by']}** at {d['decided_at'][:19]} - {d['reason']}"
            )
