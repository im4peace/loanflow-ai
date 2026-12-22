import pandas as pd
import streamlit as st

from loanflow.ui import components as cmp
from loanflow.ui import theme
from loanflow.ui.client import ApiClient


def render(api: ApiClient, user: dict) -> None:
    theme.page_header(
        "Agent control tower",
        "Execution sequence, parallel verification, retries and recovery state.",
    )
    res = api.applications(page_size=50)
    if not res["items"]:
        st.info("No applications yet. Run a scenario in Demo mode to see agents work.")
        return
    options = {f"{a['applicant_name']} - {theme.status_label(a['status'])} - {a['application_id'][:8]}": a["application_id"]
               for a in res["items"]}  # fmt: skip
    default = st.session_state.get("tower_app")
    keys = list(options)
    idx = next((i for i, k in enumerate(keys) if options[k] == default), 0)
    label = st.selectbox("Application", keys, index=idx)
    aid = options[label]
    st.session_state["tower_app"] = aid
    wf = api.workflow(aid)

    mock = wf["llm_mode"] == "mock"
    st.markdown(
        f'<div class="lf-{"warn" if mock else "ok"}"><b>Model mode: {"deterministic MOCK provider" if mock else wf["llm_mode"]}.</b> '
        + ("No external model is called; narratives are generated from templates. Token counts for the mock "
           "are deterministic estimates, not provider-billed usage." if mock else
           "Provider-reported usage is shown.") + "</div>", unsafe_allow_html=True)  # fmt: skip
    st.write("")
    c = st.columns(4)
    c[0].markdown(theme.kpi("Current stage", wf["stage"], "slate"), unsafe_allow_html=True)
    c[1].markdown(
        theme.kpi("Case status", theme.status_label(wf["status"]), ""), unsafe_allow_html=True
    )
    c[2].markdown(theme.kpi("Checkpoint", (wf["checkpoint_status"] or "none").replace("_", " "), "teal" if wf["checkpoint_status"] != "failed" else "red"),
                  unsafe_allow_html=True)  # fmt: skip
    c[3].markdown(theme.kpi("Recovery", "resumable" if wf["can_resume"] else "n/a", "amber" if wf["can_resume"] else "slate"),
                  unsafe_allow_html=True)  # fmt: skip
    st.subheader("Execution sequence")
    st.markdown(cmp.stage_tracker(wf["pipeline"]), unsafe_allow_html=True)
    st.caption(f"Correlation ID: `{wf['correlation_id'] or '-'}` - completed steps: {', '.join(wf['completed_steps']) or 'none'}"
               + (f" - governance check: {'passed' if wf['governance_ok'] else 'FAILED'}" if wf["governance_ok"] is not None else ""))  # fmt: skip
    if wf["last_error"]:
        cmp.show_reasons([("fail", wf["last_error"])])

    st.subheader("Agent executions")
    ex = wf["executions"]
    if ex:
        df = pd.DataFrame([{
            "Agent": e["agent"].replace("_", " "), "Status": e["status"], "Retries": e["retry_count"],
            "Duration (ms)": e["duration_ms"], "LLM": e["llm_provider"], "Prompt tok": e["prompt_tokens"],
            "Completion tok": e["completion_tokens"], "Evidence refs": ", ".join(e["evidence_refs"]) or "-",
            "Correlation": e["correlation_id"][:12], "Started": e["started_at"][11:19],
            "Error": e["error"] or "",
        } for e in ex])  # fmt: skip
        st.dataframe(df, hide_index=True, width="stretch")
    else:
        st.caption("No agent has run yet for this application.")

    st.subheader("Simulated integration calls (parallel verification group)")
    calls = wf["integration_calls"]
    if calls:
        df = pd.DataFrame([{
            "Integration": c["adapter"], "Scenario": c["scenario"], "Result": c["status"], "HTTP-style code": c["response_code"],
            "Retries": c["retry_count"], "Duration (ms)": c["duration_ms"], "Failure": c["failure_reason"] or "",
            "Correlation": c["correlation_id"][:12],
        } for c in calls])  # fmt: skip
        st.dataframe(df, hide_index=True, width="stretch")
        st.caption(
            "All integrations are SIMULATED. Codes mirror the simulated outcome; no external system was contacted."
        )
    else:
        st.caption("No integration calls yet.")
    if ex:
        total = sum(e["duration_ms"] or 0 for e in ex)
        st.caption(f"Sum of agent durations: {total} ms (measured by the runner).")
