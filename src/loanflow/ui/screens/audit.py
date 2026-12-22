import pandas as pd
import streamlit as st

from loanflow.ui import theme
from loanflow.ui.client import ApiClient, ApiError


def render(api: ApiClient, user: dict) -> None:
    theme.page_header(
        "Audit & governance",
        "Append-only, hash-chained events; integrity and checkpoint verification.",
    )
    if "audit:read" not in user["capabilities"]:
        st.warning(
            f"Your role ({user['role_label']}) cannot read the audit log. Sign in as an Auditor or Administrator."
        )
        return
    v1, v2 = st.columns(2)
    with v1:
        st.subheader("Integrity verification")
        if st.button("Verify hash chain and checkpoints", type="primary"):
            try:
                st.session_state["verify"] = api.audit_verify()
            except ApiError as exc:
                st.error(str(exc))
        v = st.session_state.get("verify")
        if v:
            st.markdown(f'<div class="{"lf-ok" if v["chain_ok"] else "lf-bad"}"><b>Hash chain: {"intact" if v["chain_ok"] else "BROKEN"}</b> - '
                        f"{v['events_checked']} events re-derived, head #{v.get('head_sequence')}</div>", unsafe_allow_html=True)  # fmt: skip
            cp = v["checkpoint"]
            if cp.get("configured"):
                good = cp["ok"]
                st.markdown(f'<div class="{"lf-ok" if good else "lf-bad"}" style="margin-top:.4rem"><b>External checkpoints: {"consistent" if good else "MISMATCH"}</b>'
                            f" - {cp['checkpoints']} checkpoint(s)"
                            f"{', latest at event #' + str(cp['latest_sequence']) if cp['latest_sequence'] else ' (none published yet)'}"
                            f"{' - TRUNCATION DETECTED' if cp['truncation_detected'] else ''}</div>", unsafe_allow_html=True)  # fmt: skip
            else:
                st.caption("No checkpoint store is configured.")
            for p in v["problems"] + cp.get("problems", []):
                st.error(p)
            st.caption(v["limits"])
    with v2:
        st.subheader("What this does and does not prove")
        st.markdown("- **Tamper-evident:** editing or deleting a stored event breaks the chain and is detected.\n"
                    "- **Not tamper-proof:** someone with write access to the database *and* the checkpoint file can rebuild both.\n"
                    "- **Checkpoints are a simulated anchor:** they live on the same machine, so they are not independent. "
                    "Production would publish to WORM storage or an external transparency log.\n"
                    "- Audit details carry ids, statuses and counts only; no names or document text.")  # fmt: skip
        if "audit:checkpoint" in user["capabilities"] and st.button(
            "Publish signed local checkpoint"
        ):
            try:
                st.success(
                    f"Checkpoint published at event #{api.audit_checkpoint()['sequence']} (simulated anchor)."
                )
            except ApiError as exc:
                st.error(str(exc))

    st.subheader("Audit timeline")
    c1, c2, c3, c4 = st.columns([2, 2, 2, 1])
    q = c1.text_input("Search actor / event / details", max_chars=60)
    et = c2.selectbox("Event type", ["All", "application_submitted", "agent_executed", "policy_evaluated",
                      "recommendation_issued", "human_decision_recorded", "state_transition", "integration_called",
                      "document_received", "access_denied", "login_succeeded", "login_failed", "login_rate_limited",
                      "logout", "session_rejected", "governance_check", "scenario_configured", "user_managed"])  # fmt: skip
    at = c3.selectbox("Actor type", ["All", "human", "agent", "system"])
    page = int(c4.number_input("Page", min_value=1, value=1))
    ev = api.audit_events(
        q=q,
        event_type=None if et == "All" else et,
        actor_type=None if at == "All" else at,
        page=page,
        page_size=25,
    )
    st.caption(f"{ev['total']} event(s)")
    if ev["items"]:
        df = pd.DataFrame([{"#": e["sequence"], "Time": e["timestamp"][:19].replace("T", " "), "Event": e["event_type"],
                            "Actor": f"{e['actor_type']}:{e['actor_id']}", "Application": (e["application_id"] or "")[:8],
                            "Details": ", ".join(f"{k}={v}" for k, v in e["details"].items())[:140],
                            "Hash": e["event_hash"][:10]} for e in ev["items"]])  # fmt: skip
        st.dataframe(df, hide_index=True, width="stretch")
    else:
        st.info("No audit events match.")
    st.download_button("Export sanitised audit CSV", api.audit_export(), file_name="loanflow_audit_export.csv",
                       mime="text/csv") if "audit:export" in user["capabilities"] else None  # fmt: skip

    t1, t2, t3 = st.tabs(["Human decisions", "Agent executions", "Authentication events"])
    with t1:
        h = api.audit_events(event_type="human_decision_recorded", page_size=25)
        st.dataframe(pd.DataFrame([{"Time": e["timestamp"][:19], "Reviewer": e["actor_id"], "Application": (e["application_id"] or "")[:8],
                                    **{k: str(v) for k, v in e["details"].items()}} for e in h["items"]]) if h["items"]
                     else pd.DataFrame({"info": ["No human decisions recorded yet."]}), hide_index=True, width="stretch")  # fmt: skip
    with t2:
        x = api.executions(page_size=25)
        st.dataframe(pd.DataFrame([{"Agent": e["agent"], "Status": e["status"], "Retries": e["retry_count"], "LLM": e["llm_mode"],
                                    "Evidence": ", ".join(e["evidence_refs"]) or "-", "Application": e["application_id"][:8]}
                                   for e in x["items"]]) if x["items"] else pd.DataFrame({"info": ["No executions yet."]}),
                     hide_index=True, width="stretch")  # fmt: skip
    with t3:
        rows = []
        for et_ in (
            "login_succeeded",
            "login_failed",
            "login_rate_limited",
            "logout",
            "session_rejected",
            "access_denied",
        ):
            rows += api.audit_events(event_type=et_, page_size=10)["items"]
        rows.sort(key=lambda e: e["sequence"], reverse=True)
        st.dataframe(pd.DataFrame([{"#": e["sequence"], "Time": e["timestamp"][:19], "Event": e["event_type"], "Actor": e["actor_id"],
                                    "Details": ", ".join(f"{k}={v}" for k, v in e["details"].items())} for e in rows[:40]])
                     if rows else pd.DataFrame({"info": ["No events."]}), hide_index=True, width="stretch")  # fmt: skip
    if "user:manage" in user["capabilities"]:
        with st.expander("Users and roles (administrator)"):
            st.dataframe(
                pd.DataFrame(api.users())[["username", "display_name", "role_label", "active"]],
                hide_index=True,
                width="stretch",
            )
            st.caption(
                "Administrators manage users and simulation settings. They hold no underwriting authority."
            )
