import pandas as pd
import streamlit as st

from loanflow.ui import theme
from loanflow.ui.client import ApiClient, ApiError

OUTCOMES = {"approved": ("Approve", "decide:approve"), "declined": ("Reject", "decide:decline"),
            "returned_for_info": ("Return for information", "decide:return")}  # fmt: skip


def _evidence(a: dict) -> None:
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Bureau findings (SYNTHETIC)**")
        cr = a["credit_report"]
        if cr:
            st.markdown(f"Score **{cr['credit_score']}** - active facilities: **{cr['active_facilities']}** - "
                        f"missed payments (12m): **{cr['missed_payments_12m']}** - existing monthly obligations: "
                        f"**{theme.aed(cr['existing_monthly_obligations'])}**")  # fmt: skip
            risk = (a.get("credit_assessment") or {}).get("risk_band")
            if risk:
                st.caption(f"Risk band (deterministic): {risk}")
        else:
            st.caption("No verified bureau report on file.")
        st.caption(a["bureau_disclaimer"])
    with c2:
        st.markdown("**Verified income**")
        inc = a["income_assessment"]
        if inc:
            st.markdown(f"Verified: **{theme.aed(inc['verified_monthly_income'])}** / month - method: "
                        f"**{inc['method'].replace('_', ' ')}** - stable: **{'yes' if inc['income_stable'] else 'no'}**")  # fmt: skip
        else:
            st.markdown(
                '<div class="lf-warn">No employer-verified income. Declared income is not used.</div>',
                unsafe_allow_html=True,
            )
        st.markdown(f"Declared (unverified): {theme.aed(a['applicant']['gross_monthly_income'])}")
    aff = a.get("affordability")
    if aff:
        st.markdown("**Affordability**")
        cols = st.columns(4)
        vals = [("Monthly repayment", theme.aed(aff.get("monthly_repayment") or a["monthly_repayment"])),
                ("Existing obligations", theme.aed(aff.get("existing_obligations") or "0")),
                ("Debt burden ratio", f"{theme.ratio_pct(aff.get('debt_burden_ratio'))} (max {theme.ratio_pct(aff.get('max_dbr'))})"),
                ("Affordable", "yes" if aff.get("is_affordable") else "no")]  # fmt: skip
        for col, (lab, v) in zip(cols, vals, strict=True):
            col.markdown(theme.kpi(lab, v, "slate"), unsafe_allow_html=True)
    pol = a.get("policy")
    if pol:
        st.markdown(f"**Policy findings** (policy version `{pol['policy_version']}`)")
        rows = [{"Rule": f["rule_id"], "Result": "pass" if f["passed"] else ("BLOCK" if f["severity"] == "hard" else "REFER"),
                 "Actual": f["actual"], "Limit": f["limit"], "Message": f["message"]} for f in pol["findings"]]  # fmt: skip
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    docs = a.get("documents")
    if docs:
        st.markdown(
            "**Document evidence** (extracted by deterministic code; document text never reaches a model)"
        )
        st.json(docs, expanded=False)
    with st.expander("Repayment schedule"):
        st.dataframe(pd.DataFrame(a["schedule"]), hide_index=True, width="stretch")


def render(api: ApiClient, user: dict) -> None:
    theme.page_header("Underwriting workbench", "Evidence, recommendation and the human decision.")
    res = api.applications(status="pending_human_review", page_size=50)
    decided = api.applications(status=["approved", "rejected"], page_size=10)
    if not res["items"] and not decided["items"]:
        st.info("The review queue is empty. Run a scenario in Demo mode and start its workflow.")
        return
    st.caption(f"{res['total']} case(s) awaiting human review")
    pool = res["items"] + decided["items"]
    options = {
        f"{a['applicant_name']} - {theme.status_label(a['status'])} - {a['application_id'][:8]}": a[
            "application_id"
        ]
        for a in pool
    }
    label = st.selectbox("Case", list(options))
    aid = options[label]
    a = api.assessment(aid)
    app = a["application"]
    st.markdown(
        f"### {app['applicant_name']} &nbsp; {theme.badge(app['status'])}", unsafe_allow_html=True
    )
    st.caption(f"{app['applicant_ref']} - {app['product_id']} - {theme.aed(app['requested_amount'])} / {app['tenor_months']} months - "
               f"{a['applicant']['employment_status']} - synthetic: {a['applicant']['is_synthetic']}")  # fmt: skip
    _evidence(a)

    st.subheader("Recommendation")
    recs = api.recommendations(aid)
    if not recs:
        st.warning("No recommendation has been issued for this case yet.")
        return
    r = recs[0]
    rec = r["recommendation"]
    tone = {
        "recommend_approve": "lf-ok",
        "recommend_decline": "lf-bad",
        "refer_to_human": "lf-warn",
    }.get(str(rec["outcome"]), "lf-warn")
    st.markdown(f'<div class="{tone}"><b>Agent recommendation: {rec["outcome"]}</b> (advisory only) - version {rec["version"]} - '
                f'DBR {theme.ratio_pct(rec["debt_burden_ratio"])} - policy {rec["policy_version"]}</div>', unsafe_allow_html=True)  # fmt: skip
    key = [x for x in rec["rationale"] if not x.startswith("[PASS]")]
    passed = [x for x in rec["rationale"] if x.startswith("[PASS]")]
    for line in key:
        st.markdown(f"- {line}")
    if passed:
        with st.expander(f"{len(passed)} policy checks passed"):
            for line in passed:
                st.markdown(f"- {line}")
    st.caption(
        f"Evidence refs: {', '.join(rec['evidence_refs']) or '-'} - fingerprint `{rec['application_fingerprint'][:16]}...`"
    )
    if not r["is_current"]:
        st.markdown('<div class="lf-bad"><b>STALE.</b> Material data changed after this recommendation. A decision on it '
                    "will be refused; re-run the workflow for a fresh recommendation.</div>", unsafe_allow_html=True)  # fmt: skip
    for n in a["narratives"]:
        st.markdown(f'<div class="lf-ai"><div class="tag">AI-generated narrative - not verified - never used for the decision</div>'
                    f"{n['text']}<div class='lf-note'>Source: {n['source']}. {n['note']}</div></div>", unsafe_allow_html=True)  # fmt: skip

    st.subheader("Human decision")
    decs = api.decisions(aid)
    if decs:
        d = decs[0]
        st.markdown(f'<div class="lf-ok"><b>Decision recorded:</b> {d["summary"]}<br>By <b>{d["decided_by"]}</b> at '
                    f"{d['decided_at'][:19]} - reason: {d['reason']}<br>Resulting status: {d['resulting_status']} - "
                    f"decision id <code>{d['decision_id']}</code></div>", unsafe_allow_html=True)  # fmt: skip
        st.caption("No booking or disbursement exists in this product.")
        return
    if app["status"] != "pending_human_review":
        st.info("This case is not awaiting a human decision.")
        return
    allowed = {k: v for k, v in OUTCOMES.items() if v[1] in user["capabilities"]}
    if not allowed:
        st.markdown(f'<div class="lf-warn">Your role ({user["role_label"]}) may view this case but cannot record decisions. '
                    "Administrators and auditors do not hold underwriting authority.</div>", unsafe_allow_html=True)  # fmt: skip
        return
    st.caption(f"You are signed in as **{user['display_name']}** ({user['role_label']}). The decision is recorded under this "
               "server-verified identity; it cannot be changed here.")  # fmt: skip
    if "decide:approve" not in user["capabilities"]:
        st.caption("Risk reviewers can reject or return a case but cannot approve it.")
    with st.form(f"decide-{aid}"):
        outcome = st.radio(
            "Decision", list(allowed), format_func=lambda k: allowed[k][0], horizontal=True
        )
        reason = st.text_area("Reason (required, recorded in the audit trail)", max_chars=1000)
        ok = st.checkbox("I have reviewed the evidence above and the policy findings.")
        go = st.form_submit_button("Record decision", type="primary")
    if go:
        if len(reason.strip()) < 5 or not ok:
            st.error("A reason of at least 5 characters and the confirmation are required.")
            return
        try:
            api.decide(aid, {"recommendation_id": rec["recommendation_id"], "recommendation_version": rec["version"],
                             "application_fingerprint": rec["application_fingerprint"], "outcome": outcome, "reason": reason.strip()})  # fmt: skip
            st.rerun()
        except ApiError as exc:
            st.error(f"Decision refused: {exc}")
