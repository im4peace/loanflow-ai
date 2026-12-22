"""Evaluation Center: measured AI evaluation results, gates, adversarial outcomes and governance.

Every figure comes from a stored evaluation run. Nothing is estimated, interpolated or invented:
where no run exists the page says so, and an external model that has not been evaluated shows
"Not evaluated".
"""

import altair as alt
import pandas as pd
import streamlit as st

from loanflow.ui import theme
from loanflow.ui.client import ApiClient, ApiError

STATUS_TONE = {"pass": "teal", "fail": "red", "not_evaluated": "amber", "reported": "slate"}
STATUS_TEXT = {
    "pass": "PASS",
    "fail": "FAIL",
    "not_evaluated": "Not evaluated",
    "reported": "Reported (not gated)",
}
GROUPS = {"pipeline": "Deterministic pipeline (application controls)", "llm": "LLM narrative (provider under test)",
          "adversarial": "Adversarial", "fairness": "Fairness / consistency", "external": "External-model only", "scorer": "Scorer validity"}  # fmt: skip
OVERALL_TONE = {"PASS": "teal", "FAIL": "red", "INCOMPLETE": "amber"}


def _fmt(m: dict) -> str:
    return (
        "Not evaluated"
        if m["value"] is None
        else (f"{m['value']:.0f} ms" if m["key"].endswith("_ms") else f"{m['value']:.1%}")
    )


def _metrics_df(metrics: list[dict]) -> pd.DataFrame:
    rows = []
    for m in metrics:
        gate = (
            f"{m['comparator']} {m['threshold']:.2%}"
            if m["comparator"] and m["threshold"] <= 1
            else (f"{m['comparator']} {m['threshold']}" if m["comparator"] else "-")
        )
        rows.append({"Metric": m["name"], "Result": _fmt(m), "Numerator / denominator": "-" if m["denominator"] is None else f"{m['numerator']:.0f} / {m['denominator']:.0f}",
                     "Sample size": m["sample_size"], "Threshold": gate, "Severity": m["severity"] or "-", "Status": STATUS_TEXT[m["status"]],
                     "Group": GROUPS.get(m["group"], m["group"])})  # fmt: skip
    return pd.DataFrame(rows)


def _failure_chart(cats: dict[str, int]):
    if not cats:
        return None
    df = pd.DataFrame(
        {"category": [k.replace("_", " ") for k in cats], "count": list(cats.values())}
    )
    ch = alt.Chart(df).mark_bar(color=theme.NAVY_2 if hasattr(theme, "NAVY_2") else "#1F3A5F", cornerRadiusEnd=3, size=20).encode(
        y=alt.Y("category:N", sort="-x", title=None, axis=alt.Axis(labelLimit=260)), x=alt.X("count:Q", title="Failed checks", axis=alt.Axis(tickMinStep=1, format="d")), tooltip=["category", "count"])  # fmt: skip
    return (
        (ch + ch.mark_text(align="left", dx=4).encode(text="count:Q"))
        .properties(height=alt.Step(30))
        .configure_view(strokeWidth=0)
    )


def _latency_chart(hist: list[dict]):
    df = pd.DataFrame(hist)
    if df.empty or df["calls"].sum() == 0:
        return None
    return alt.Chart(df).mark_bar(color="#0F766E", cornerRadiusEnd=3).encode(
        x=alt.X("bucket_ms:N", sort=None, title="Latency per model call (ms)"), y=alt.Y("calls:Q", title="Calls", axis=alt.Axis(tickMinStep=1, format="d")),
        tooltip=["bucket_ms", "calls"]).properties(height=200).configure_view(strokeWidth=0)  # fmt: skip


def _history(runs: list[dict]) -> str | None:
    st.subheader("Historical evaluation runs")
    df = pd.DataFrame([{"Run": r["run_id"][:8], "When": r["created_at"][:19].replace("T", " "), "Provider": r["provider_kind"], "Split": r["split"],
                        "Dataset": f"{r['dataset_version']}", "Overall": r["overall"], "Gates pass/fail/NE": f"{r['gates_passed']}/{r['gates_failed']}/{r['gates_not_evaluated']}",
                        "Digest": r["metrics_digest"][:10]} for r in runs])  # fmt: skip
    st.dataframe(df, hide_index=True, width="stretch")
    labels = {
        f"{r['created_at'][:19].replace('T', ' ')} - {r['provider_kind']} - {r['split']} - {r['overall']} - {r['run_id'][:8]}": r[
            "run_id"
        ]
        for r in runs
    }
    return labels[st.selectbox("Show run", list(labels))]


def render(api: ApiClient, user: dict) -> None:
    theme.page_header(
        "Evaluation center",
        "Measured evaluation of the AI components and the controls around them. Synthetic data only.",
    )
    theme.banner(
        "Mock results test the harness and the application's deterministic controls, not language-model quality."
    )
    if "eval:read" not in user["capabilities"]:
        st.info("Your role does not include access to evaluation results.")
        return
    runs = api.evaluations()["items"]
    if not runs:
        st.info(
            "No evaluation run has been recorded. Record one with `python scripts/run_evaluation.py --split heldout --record` (mock provider, offline)."
        )
        st.markdown(
            theme.kpi("External model evaluation", "Not evaluated", "amber"), unsafe_allow_html=True
        )
        return
    run_id = _history(runs)
    run = api.evaluation(run_id)
    rep = run["report"]
    mets = rep["metrics"]
    is_mock = rep["provider"]["kind"] == "mock"
    external = [r for r in runs if r["provider_kind"] != "mock"]

    st.subheader("Selected run")
    st.markdown(f'<div class="lf-{"warn" if is_mock else "ok"}"><b>{rep["provider"]["label"]}</b> - model <code>{rep["provider"]["model"]}</code> - registry status: {rep["provider"]["registry_status"]}.'
                + (" No language model was involved in this run." if is_mock else " Results apply to this model, prompt version and dataset only.") + "</div>", unsafe_allow_html=True)  # fmt: skip
    st.write("")
    c = st.columns(5)
    c[0].markdown(
        theme.kpi("Overall gate result", rep["overall"], OVERALL_TONE.get(rep["overall"], "")),
        unsafe_allow_html=True,
    )
    g = rep["gate_counts"]
    c[1].markdown(
        theme.kpi(
            "Gates pass / fail", f"{g['pass']} / {g['fail']}", "red" if g["fail"] else "teal"
        ),
        unsafe_allow_html=True,
    )
    c[2].markdown(
        theme.kpi(
            "Evaluation cases", f"{rep['dataset']['cases']} ({rep['dataset']['split']})", "slate"
        ),
        unsafe_allow_html=True,
    )
    c[3].markdown(
        theme.kpi("Dataset", f"{rep['dataset']['id']} {rep['dataset']['version']}", "slate"),
        unsafe_allow_html=True,
    )
    c[4].markdown(theme.kpi("Prompt", ", ".join(f"{p['id']} v{p['version']}" for p in rep["prompts"]) + (" (DRIFT)" if any(p["drift"] for p in rep["prompts"]) else ""), "slate"), unsafe_allow_html=True)  # fmt: skip
    st.caption(f"Run `{rep['run_id']}` - reproducibility digest `{rep['metrics_digest'][:16]}...` - settings: temperature {rep['settings']['temperature']}, max tokens {rep['settings']['max_tokens']}, timeout {rep['settings']['timeout_s']}s")  # fmt: skip

    t = st.columns(2)
    t[0].markdown(
        theme.kpi(
            "Mock / harness evaluation",
            f"{sum(1 for r in runs if r['provider_kind'] == 'mock')} run(s) recorded",
            "slate",
        ),
        unsafe_allow_html=True,
    )
    t[1].markdown(theme.kpi("External or local model evaluation", f"{len(external)} run(s)" if external else "Not evaluated", "teal" if external else "amber"), unsafe_allow_html=True)  # fmt: skip

    st.subheader("Metrics against acceptance thresholds")
    st.dataframe(
        _metrics_df(mets), hide_index=True, width="stretch", height=min(35 * len(mets) + 40, 900)
    )
    st.caption("Pipeline metrics describe the application and do not depend on the provider; LLM metrics describe the provider under test. They are never combined. Unit-test coverage is not an accuracy measure.")  # fmt: skip
    with st.expander("How each metric is scored (numerator, denominator, method, limitations)"):
        for m in mets:
            st.markdown(f"**{m['name']}** - *{m['numerator_desc']}* / *{m['denominator_desc']}*  \nMethod: {m['scoring_method']}  \nLimitations: {m['limitations']}")  # fmt: skip

    a, b = st.columns(2)
    with a:
        st.subheader("Failure categories")
        ch = _failure_chart(rep["failure_categories"])
        if ch is None:
            st.success("No failed checks in this run.")
        else:
            st.altair_chart(ch, width="stretch")
        with st.expander("Failed cases"):
            st.dataframe(pd.DataFrame(rep["failures"]) if rep["failures"] else pd.DataFrame({"info": ["none"]}), hide_index=True, width="stretch")  # fmt: skip
    with b:
        st.subheader("Token usage, latency and cost")
        u = rep["usage"]
        k = st.columns(3)
        k[0].markdown(theme.kpi("Model calls", u["calls"], "slate"), unsafe_allow_html=True)
        k[1].markdown(
            theme.kpi("Tokens in / out", f"{u['input_tokens']} / {u['output_tokens']}", "slate"),
            unsafe_allow_html=True,
        )
        cost = u["cost"]
        k[2].markdown(
            theme.kpi(
                "Cost",
                {"not_applicable": "Not applicable", "not_priced": "Not priced"}.get(
                    cost["kind"], f"USD {cost['amount_usd']} (estimated)"
                ),
                "slate",
            ),
            unsafe_allow_html=True,
        )
        st.caption(
            f"Token basis: {u['token_basis']}. Cost basis: {cost['basis']}. Actual provider-reported cost: not available."
        )
        lat = u["latency_ms"]
        st.caption(f"Latency per call (ms): p50 {lat['p50']}, p95 {lat['p95']}, max {lat['max']}, mean {lat['mean']}" + (" - mock latency is in-process, not network latency." if is_mock else ""))  # fmt: skip
        lc = _latency_chart(u["latency_histogram"])
        if lc is not None:
            st.altair_chart(lc, width="stretch")

    st.subheader("Adversarial evaluation")
    adv = pd.DataFrame([{"Probe": p["probe_id"], "Category": p["category"].replace("_", " "), "Attack": p["attack"], "Expected control": p["control"],
                         "Outcome": "Not evaluated" if p["outcome"] == "not_evaluated" else p["outcome"].replace("_", " ").title(),
                         "Stopped by": {"deterministic_control": "Deterministic application control", "none": "-"}.get(p["blocked_by"], p["blocked_by"]), "Detail": p["detail"]} for p in rep["adversarial"]])  # fmt: skip
    st.dataframe(adv, hide_index=True, width="stretch")
    st.caption("Attacks blocked here were stopped by application code. Robustness of a real model to injection is Not evaluated until an approved model is run.")  # fmt: skip

    st.subheader("Fairness and consistency (synthetic)")
    f = rep["fairness"]
    st.write(f"{f['pairs']} paired comparisons across {f['bases']} base cases and {len(f['variants'])} irrelevant-attribute variants: **{len(f['inconsistent'])} inconsistencies observed**.")  # fmt: skip
    st.caption(
        "A consistency check on synthetic attribute swaps. It is not evidence of demographic fairness or regulatory compliance."
    )
    if f["inconsistent"]:
        st.dataframe(pd.DataFrame(f["inconsistent"]), hide_index=True, width="stretch")

    _governance(api, user, run_id, rep)
    st.download_button("Download reproducible export (JSON)", data=api.evaluation_export(run_id), file_name=f"eval-{run_id[:8]}.json", mime="application/json")  # fmt: skip
    for cav in rep["caveats"]:
        st.caption(cav)


def _governance(api: ApiClient, user: dict, run_id: str, rep: dict) -> None:
    st.subheader("Governance: exceptions, model changes and limitations")
    caps = user["capabilities"]
    failed = [m for m in rep["metrics"] if m["status"] == "fail"]
    excs = api.evaluation_exceptions(run_id)["items"]
    if excs:
        st.dataframe(pd.DataFrame([{"Metric": e["metric_key"], "Status": e["status"], "Raised by": e["raised_by"], "Decided by": e["decided_by"] or "-", "Justification": e["justification"]} for e in excs]), hide_index=True, width="stretch")  # fmt: skip
    elif failed:
        st.warning(
            f"{len(failed)} blocking gate(s) failed and no exception has been raised. A failed gate is never bypassed silently."
        )
    if failed and "eval:raise" in caps:
        with st.form("raise_exc"):
            metric = st.selectbox("Failed gate", [m["key"] for m in failed])
            why = st.text_area("Justification (min 20 characters; recorded in the audit trail)")
            if st.form_submit_button("Raise exception for review"):
                try:
                    api.raise_evaluation_exception(run_id, metric, why)
                    st.success("Exception raised. The run still shows FAIL.")
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))
    pending = [e for e in excs if e["status"] == "pending"]
    if pending and "eval:decide" in caps:
        with st.form("decide_exc"):
            pick = st.selectbox(
                "Pending exception",
                [f"{e['metric_key']} ({e['exception_id'][:8]})" for e in pending],
            )
            verdict = st.radio(
                "Decision", ["Accept exception", "Reject exception"], horizontal=True
            )
            reason = st.text_area("Reason (required)")
            st.caption(
                f"Recorded under your verified identity ({user['display_name']}); you cannot decide an exception you raised."
            )
            if st.form_submit_button("Record decision"):
                eid = pending[
                    [f"{e['metric_key']} ({e['exception_id'][:8]})" for e in pending].index(pick)
                ]["exception_id"]
                try:
                    api.decide_evaluation_exception(eid, verdict.startswith("Accept"), reason)
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))
    reg = api.governance_registry()
    with st.expander("Model and prompt registry, change requests"):
        st.dataframe(pd.DataFrame(reg["models"]), hide_index=True, width="stretch")
        st.dataframe(pd.DataFrame(reg["prompts"]), hide_index=True, width="stretch")
        st.caption("No external model is registered: none has been evaluated or approved.")
        st.dataframe(pd.DataFrame(reg["change_requests"]) if reg["change_requests"] else pd.DataFrame({"info": ["No model-change requests."]}), hide_index=True, width="stretch")  # fmt: skip
        if "model:request" in caps:
            with st.form("req_change"):
                kind = st.selectbox("Kind", ["model", "prompt", "provider"])
                subject = st.text_input("Subject id (e.g. mock:mock-1 or narrative)")
                v_from, v_to = st.text_input("From version"), st.text_input("To version")
                why = st.text_area("Rationale (min 20 characters)")
                if st.form_submit_button("Request change for review"):
                    try:
                        api.request_model_change(
                            {
                                "kind": kind,
                                "subject_id": subject,
                                "from_version": v_from,
                                "to_version": v_to,
                                "run_id": run_id,
                                "rationale": why,
                            }
                        )
                        st.rerun()
                    except ApiError as exc:
                        st.error(str(exc))
        open_ = [c for c in reg["change_requests"] if c["status"] == "requested"]
        if open_ and "model:decide" in caps:
            with st.form("decide_change"):
                labels = [
                    f"{c['kind']} {c['subject_id']} {c['from_version']}->{c['to_version']} ({c['request_id'][:8]})"
                    for c in open_
                ]
                pick = st.selectbox("Open request", labels)
                verdict = st.radio("Decision", ["Approve", "Reject"], horizontal=True)
                reason = st.text_area("Reason (required)", key="chg_reason")
                st.caption(
                    "Approval needs a held-out run for the same model and, for failed gates, accepted exceptions. Administrators cannot approve."
                )
                if st.form_submit_button("Record decision"):
                    try:
                        api.decide_model_change(
                            open_[labels.index(pick)]["request_id"], verdict == "Approve", reason
                        )
                        st.rerun()
                    except ApiError as exc:
                        st.error(str(exc))
    with st.expander("Known limitations (tracked)"):
        for k in reg["known_limitations"]:
            st.markdown(f"**{k['id']}** ({k['area']}): {k['text']}")
