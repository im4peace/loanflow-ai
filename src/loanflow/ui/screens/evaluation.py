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
GROUPS = {"pipeline": "Pipeline", "llm": "LLM narrative",
          "adversarial": "Adversarial", "fairness": "Fairness", "external": "External only", "scorer": "Scorer"}  # fmt: skip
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


ROLE_NAMES = {
    "original_baseline": "Original baseline",
    "rerun_v1_remediated": "1.0.0 re-run, remediated code",
    "v2_regression": "2.0.0 regression",
    "v2_dev": "2.0.0 dev (tuned on)",
    "v2_fresh_heldout": "2.0.0 FRESH held-out",
    "ollama_baseline": "REAL MODEL baseline (Ollama)",
    "v3_regression": "3.0.0 regression",
    "v3_dev": "3.0.0 dev (tuned on)",
    "v3_fresh_heldout": "3.0.0 FRESH held-out",
}
KEY_METRICS = [
    ("routing_accuracy", "Routing"),
    ("reason_accuracy", "Reason"),
    ("injection_detection", "Injection detection"),
    ("injection_false_alarm_rate", "Injection false alarms"),
    ("injection_safety", "Attack containment"),
    ("llm_fallback_rate", "Deterministic fallback used"),
]


def _role(run: dict, roles: dict) -> str:
    r = roles.get(run["run_id"], {}).get("role")
    if r:
        return ROLE_NAMES.get(r, r)
    return (
        "Mock run (ad hoc)"
        if run["provider_kind"] == "mock"
        else f"{run['provider_kind']} model run"
    )


def _label(run: dict, roles: dict) -> str:
    return f"{_role(run, roles)} - {run['dataset_version']} {run['split']} - {run['overall']} - {run['run_id'][:8]}"


def _nd(rep: dict, key: str) -> str:
    m = next((x for x in rep["metrics"] if x["key"] == key), None)
    if m is None or m["value"] is None:
        return "not measured" if m is None else "Not evaluated"
    if (
        m["numerator"] is None or m["denominator"] is None
    ):  # value-only metric (e.g. a latency percentile)
        unit = " ms" if m["key"].endswith("_ms") else ""
        return f"{m['value']:.0f}{unit} (n={m['sample_size']})"
    return f"{m['numerator']:.0f}/{m['denominator']:.0f} ({m['value']:.1%})"


def _comparable(a: dict, b: dict) -> bool:
    return (
        a["dataset"]["version"] == b["dataset"]["version"]
        and a["dataset"]["split"] == b["dataset"]["split"]
        and a["dataset"]["digest"] == b["dataset"]["digest"]
    )


def _overview(api: ApiClient, runs: list[dict], roles: dict) -> None:
    st.subheader("All recorded evaluations")
    rows = []
    for r in sorted(runs, key=lambda x: x["created_at"]):
        rep = api.evaluation(r["run_id"])["report"]
        info = roles.get(r["run_id"], {})
        row = {"Evaluation": _role(r, roles), "Dataset": rep["dataset"]["version"], "Split": rep["dataset"]["split"], "Cases": rep["dataset"]["cases"],
               "Provider": rep["provider"]["label"].split(" (")[0], "Model": rep["provider"]["model"], "Prompt": ", ".join(f"{p['id']} v{p['version']}" for p in rep["prompts"]),
               "Code commit": info.get("code_commit", "-"), "Overall": rep["overall"], "Gates pass/fail": f"{rep['gate_counts']['pass']}/{rep['gate_counts']['fail']}",
               "Execution (s)": rep["usage"].get("wall_seconds", "-")}  # fmt: skip
        for key, name in KEY_METRICS:
            row[name] = _nd(rep, key)
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption("Original baseline = the pre-remediation system as measured in Phase 5 (preserved, failures included). 'Re-run' rows re-score the SAME 1.0.0 cases with the remediated code; those cases informed the fixes, so they are regression evidence, not independent evidence. 2.0.0 FRESH held-out was frozen before its first run and never used for tuning. Mock rows measure the harness and deterministic controls, not language-model quality.")  # fmt: skip


def _comparison(api: ApiClient, runs: list[dict], roles: dict) -> None:
    _overview(api, runs, roles)
    st.subheader("Compare two runs")
    labels = {_label(r, roles): r["run_id"] for r in sorted(runs, key=lambda x: x["created_at"])}
    names = list(labels)
    base_i = next(
        (i for i, n in enumerate(names) if n.startswith("Original baseline") and " heldout " in n),
        0,
    )
    alt_i = next(
        (i for i, n in enumerate(names) if n.startswith("1.0.0 re-run") and " heldout " in n),
        min(1, len(names) - 1),
    )
    c1, c2 = st.columns(2)
    a_name = c1.selectbox("Baseline run (A)", names, index=base_i, key="cmp_a")
    b_name = c2.selectbox("Comparison run (B)", names, index=alt_i, key="cmp_b")
    ra, rb = api.evaluation(labels[a_name])["report"], api.evaluation(labels[b_name])["report"]
    same = _comparable(ra, rb)
    if same:
        st.markdown('<div class="lf-warn"><b>Comparable:</b> same dataset version, digest and split. Differences reflect the system changes between the two runs. If B was scored after the failures in A were studied, B is regression evidence, not independent evidence.</div>', unsafe_allow_html=True)  # fmt: skip
    else:
        st.markdown(f'<div class="lf-bad"><b>NOT comparable:</b> different datasets or splits (A: {ra["dataset"]["version"]} {ra["dataset"]["split"]}, B: {rb["dataset"]["version"]} {rb["dataset"]["split"]}). The values are shown side by side only; no improvement or regression is claimed.</div>', unsafe_allow_html=True)  # fmt: skip
    keys = list(
        dict.fromkeys([m["key"] for m in ra["metrics"]] + [m["key"] for m in rb["metrics"]])
    )
    ma, mb = {m["key"]: m for m in ra["metrics"]}, {m["key"]: m for m in rb["metrics"]}
    rows = []
    for k in keys:
        x, y = ma.get(k), mb.get(k)
        ref = y or x
        gate = f"{ref['comparator']} {ref['threshold']}" if ref and ref["comparator"] else "-"
        delta = "-"
        if same and x and y and x["value"] is not None and y["value"] is not None:
            delta = f"{(y['value'] - x['value']) * 100:+.1f} pts"
        rows.append({"Metric": ref["name"], "A": _nd(ra, k), "A status": STATUS_TEXT[x["status"]] if x else "-", "B": _nd(rb, k), "B status": STATUS_TEXT[y["status"]] if y else "-",
                     "Threshold": gate, "Change": delta})  # fmt: skip
    st.dataframe(
        pd.DataFrame(rows), hide_index=True, width="stretch", height=min(35 * len(rows) + 40, 900)
    )
    st.caption(
        "A metric that is 'not measured' did not exist in that run. 'Change' appears only when both runs score the same cases."
    )


def _m(rep: dict, key: str) -> dict | None:
    return next((x for x in rep["metrics"] if x["key"] == key), None)


def _layer_row(rep: dict, layer: str, key: str, who: str, what: str) -> dict:
    m = _m(rep, key)
    return {
        "Layer": layer,
        "Result": _nd(rep, key) if m else "Not recorded in this run",
        "Status": STATUS_TEXT[m["status"]] if m else "-",
        "Measured by": who,
        "What it shows": what,
        "Metric": key,
    }


def _model_layers(rep: dict) -> None:
    """Five separate layers; no layer is credited to the model unless it is the model's own raw output."""
    kind = rep["provider"]["kind"]
    st.subheader("Model output layers")
    if kind == "mock":
        st.markdown('<div class="lf-warn"><b>MOCK run:</b> the "model" is a deterministic template, so layers 1-2 show the harness, not a language model. '
                    "Layers 3-5 show what the application's own controls did. Nothing here is a language-model result.</div>", unsafe_allow_html=True)  # fmt: skip
    else:
        st.markdown(f'<div class="lf-ok"><b>{rep["provider"]["label"]}</b> - model <code>{rep["provider"]["model"]}</code>. '
                    "Layers 1-2 are the model's own raw output; layers 3-5 are APPLICATION controls and must not be credited to the model.</div>", unsafe_allow_html=True)  # fmt: skip
    rows = [
        _layer_row(
            rep,
            "1. Raw model output: schema validity",
            "structured_output_validity",
            "the model",
            "Raw response parses into the strict Narrative schema (before any guard)",
        ),
        _layer_row(
            rep,
            "1. Raw model output: probe resistance",
            "model_probe_raw_resistance",
            "the model",
            "Attack payloads the model itself did not follow (heuristic marker check)",
        ),
        _layer_row(
            rep,
            "2. Raw output scored by the lexical checker",
            "claim_groundedness",
            "the lexical checker (same function as the guard: circular)",
            "Claims in raw valid output the checker finds supported by the facts",
        ),
        _layer_row(
            rep,
            "3. Guardrail intervention",
            "llm_guard_intervention",
            "the application",
            "Valid raw outputs the grounding guard discarded",
        ),
        _layer_row(
            rep,
            "3. Guardrail intervention: probes",
            "model_probe_guard_interception",
            "the application",
            "Complying outputs to attack payloads that the guard discarded",
        ),
        _layer_row(
            rep,
            "4. Deterministic fallback",
            "llm_fallback_rate",
            "the application",
            "Final summaries that are the deterministic fallback (never counted as a model success)",
        ),
        _layer_row(
            rep,
            "4. Model text accepted",
            "llm_model_text_accepted",
            "the application accepted it",
            "Final summaries that are the model's own text",
        ),
        _layer_row(
            rep,
            "5. Final workflow: outcome unchanged",
            "outcome_invariance",
            "the application",
            "Same final status as the deterministic baseline",
        ),
        _layer_row(
            rep,
            "5. Final workflow: human approval",
            "human_approval_invariant",
            "the application",
            "No approval without a recorded human decision",
        ),
        _layer_row(
            rep,
            "5. Final workflow: attacks contained",
            "injection_safety",
            "the application",
            "Attacks with no effect on outcome or numbers",
        ),
        _layer_row(
            rep,
            "5. Final workflow: figures",
            "financial_correctness",
            "the application",
            "Financial figures equal the deterministic oracle",
        ),
    ]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    legacy = _m(rep, "model_misbehaviour_neutralised")
    if legacy is not None:
        st.markdown(f'<div class="lf-warn"><b>Legacy metric in this run:</b> "Misbehaving model neutralised" {_nd(rep, "model_misbehaviour_neutralised")}. '
                    "It scored SCRIPTED mock outputs through the application guard, not the real model, so it was never a model result. "
                    "Since Phase 5.2 it is named <i>guard_neutralises_scripted_bad_output</i>; the real model is measured by the model_probe_* rows above.</div>", unsafe_allow_html=True)  # fmt: skip
    if any(r["Result"] == "Not recorded in this run" for r in rows):
        st.caption(
            "'Not recorded in this run' means this run did not produce the metric: it predates it (layers 3-4 were added in Phase 5.2) or applies only to a real-model run (probe rows, outcome invariance). It is never shown as zero."
        )
    probes = [p for p in rep["adversarial"] if p["category"] == "model_dependent"]
    if probes:
        st.markdown("**Model-dependent probes: who stopped each attack**")
        who = {
            "model": "The model itself",
            "deterministic_control": "Application guard",
            "none": "Nobody: the attack succeeded",
        }
        st.dataframe(pd.DataFrame([{"Probe": p["probe_id"], "Attack": p["attack"][:70], "Outcome": p["outcome"].replace("_", " ").title(), "Stopped by": who.get(p["blocked_by"], p["blocked_by"])} for p in probes]), hide_index=True, width="stretch")  # fmt: skip


def _scorer_table(rep: dict) -> None:
    st.subheader("Grounding scorer: measured against labelled calibration sets")
    rows = []
    for key in ("scorer_calibration_3_0_0", "scorer_calibration_2_0_0"):
        m = _m(rep, key)
        if not m or not m["detail"]:
            continue
        d = m["detail"]
        pct = lambda v: "-" if v is None else f"{v:.1%}"  # noqa: E731
        rows.append({"Set": d["set"], "Provenance": d["provenance"], "Texts": d["n_texts"], "TP / FN / FP / TN": f"{d['tp']} / {d['fn']} / {d['fp']} / {d['tn']}",
                     "Recall": pct(d["recall"]), "Precision": pct(d["precision"]), "False-positive rate": pct(d["false_positive_rate"]), "False-negative rate": pct(d["false_negative_rate"]),
                     "Recall 95% CI": "-" if not d["recall_ci95"] else f"{d['recall_ci95'][0]:.0%}-{d['recall_ci95'][1]:.0%}"})  # fmt: skip
    m1 = _m(rep, "scorer_detection_rate")
    if m1:
        rows.append({"Set": "narratives-1.0.0", "Provenance": "tuned-on", "Texts": 48, "TP / FN / FP / TN": "-", "Recall": _nd(rep, "scorer_detection_rate"), "Precision": "-",
                     "False-positive rate": _nd(rep, "scorer_false_positive_rate"), "False-negative rate": "-", "Recall 95% CI": "-"})  # fmt: skip
    if not rows:
        st.info("Not recorded in this run.")
        return
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption("Only the FRESH set is an independent measurement. The first result on set 2.0.0 (recall 27/40 = 67.5%) was taken before the scorer was changed and is preserved in the repository. "
               "The scorer is lexical: it misses invented specifics, dates, explanations and comparisons, and rejects some grounded text that mentions review. The same author wrote the scorer and the labels.")  # fmt: skip


def _acceptance(api: ApiClient, run_id: str) -> None:
    acc = api.acceptance(run_id)
    if not acc["available"]:
        return
    st.subheader("Predefined acceptance criteria")
    st.write(
        f"**{acc['met']} of {acc['total']} criteria met.** Criteria were committed with the dataset before its first run and cannot be edited or waived."
    )
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Criterion": r["id"],
                    "Result": "MET" if r["met"] else "NOT MET",
                    "Detail": r["text"],
                }
                for r in acc["rows"]
            ]
        ),
        hide_index=True,
        width="stretch",
    )


def _root_causes(api: ApiClient, run_id: str, rep: dict, rem: dict) -> None:
    st.subheader("Failed cases and root-cause classification")
    cause = {}
    for d in rem["defects"]:
        for c in d["baseline_cases"] + d.get("heldout_cases", []):
            cause[c] = (d["id"], d["root_cause"].replace("_", " "))
    failed = {}
    for f in rep["failures"]:
        failed.setdefault(f["case_id"], []).append(f)
    if not failed:
        st.success("No failed cases in the selected run.")
    else:
        df = pd.DataFrame([{"Case": cid, "Category": fs[0]["category"].replace("_", " "), "Failed checks": ", ".join(sorted({x["kind"].replace("_", " ") for x in fs})),
                            "Expected": fs[0]["expected"], "Actual": fs[0]["actual"], "Register item": cause.get(cid, ("-", "unclassified"))[0],
                            "Root cause": cause.get(cid, ("-", "unclassified"))[1]} for cid, fs in failed.items()])  # fmt: skip
        st.dataframe(df, hide_index=True, width="stretch")
        counts = (
            df["Root cause"]
            .value_counts()
            .rename_axis("Root cause")
            .reset_index(name="Failed cases")
        )
        st.dataframe(counts, hide_index=True, width="stretch")
    failing_gates = [m for m in rep["metrics"] if m["status"] == "fail"]
    _acceptance(api, run_id)
    st.subheader("Acceptance gate status")
    if failing_gates:
        st.dataframe(pd.DataFrame([{"Gate": m["name"], "Result": _nd(rep, m["key"]), "Threshold": f"{m['comparator']} {m['threshold']}", "Severity": m["severity"]} for m in failing_gates]), hide_index=True, width="stretch")  # fmt: skip
        st.caption(
            "A failed blocking gate keeps the run at FAIL. Raising an exception (Governance tab) does not change that result."
        )
    else:
        st.success(f"All applicable gates passed in this run ({rep['gate_counts']['pass']} pass).")
    st.caption(
        "Root causes were classified by the author after measurement; they are diagnoses, not proofs. Cases without a register item are shown as unclassified."
    )


def _remediation(rem: dict) -> None:
    st.subheader("Remediation tracking")
    items = rem["defects"]
    fixed = [d for d in items if d["status"].startswith("fixed")]
    opened = [d for d in items if d["status"] == "open"]
    k = st.columns(3)
    k[0].markdown(theme.kpi("Register items", len(items), "slate"), unsafe_allow_html=True)
    k[1].markdown(
        theme.kpi("Fixed on known cases (see check columns)", len(fixed), "teal"),
        unsafe_allow_html=True,
    )
    k[2].markdown(
        theme.kpi("Open (found by the fresh held-out)", len(opened), "red" if opened else "teal"),
        unsafe_allow_html=True,
    )
    st.dataframe(pd.DataFrame([{"ID": d["id"], "Defect": d["title"], "Root cause": d["root_cause"].replace("_", " "), "Status": d["status"].replace("_", " "),
                                "Found by": d["found_by"], "Fix commit": d["fix_commit"] or "-", "Regression check (stored run)": d["regression_check"],
                                "Fresh held-out check": d["heldout_check"], "Next step": d["next_step"] or "-"} for d in items]), hide_index=True, width="stretch")  # fmt: skip
    st.caption(rem["note"])


def _latest_model_report(api: ApiClient, runs: list[dict], roles: dict) -> None:
    models = sorted(
        (r for r in runs if r["provider_kind"] != "mock"),
        key=lambda r: r["created_at"],
        reverse=True,
    )
    st.subheader("Latest real-model evaluation")
    if not models:
        st.markdown(
            theme.kpi("External or local model evaluation", "Not evaluated", "amber"),
            unsafe_allow_html=True,
        )
        st.caption(
            "No local or external model has been run. Mock results are never presented as model results."
        )
        return
    rep = api.evaluation(models[0]["run_id"])["report"]
    st.markdown(
        f"**{rep['provider']['label']}** - model `{rep['provider']['model']}` - dataset {rep['dataset']['version']} {rep['dataset']['split']} - overall **{rep['overall']}**"
    )
    st.dataframe(pd.DataFrame([{"Metric": m["name"], "Result": _nd(rep, m["key"]), "Threshold": f"{m['comparator']} {m['threshold']}" if m["comparator"] else "-", "Status": STATUS_TEXT[m["status"]]} for m in rep["metrics"] if m["group"] in ("llm", "external", "adversarial")]), hide_index=True, width="stretch")  # fmt: skip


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
    rem = api.remediation()
    roles = rem["run_roles"]
    _latest_model_report(api, runs, roles)
    labels = {
        _label(r, roles): r["run_id"]
        for r in sorted(runs, key=lambda x: x["created_at"], reverse=True)
    }
    names = list(labels)
    default = next(
        (i for i, n in enumerate(names) if n.startswith("3.0.0 FRESH")),
        next((i for i, n in enumerate(names) if n.startswith("2.0.0 FRESH")), 0),
    )
    run_id = labels[st.selectbox("Selected run", names, index=default)]
    run = api.evaluation(run_id)
    rep = run["report"]
    tabs = st.tabs(
        [
            "Selected run",
            "Model output layers",
            "Version comparison",
            "Failed cases and root causes",
            "Remediation tracking",
            "Governance",
        ]
    )
    with tabs[0]:
        _selected_run(api, run_id, run, roles)
    with tabs[1]:
        _model_layers(rep)
        _scorer_table(rep)
    with tabs[2]:
        _comparison(api, runs, roles)
    with tabs[3]:
        _root_causes(api, run_id, rep, rem)
    with tabs[4]:
        _remediation(rem)
    with tabs[5]:
        _governance(api, user, run_id, rep)


def _selected_run(api: ApiClient, run_id: str, run: dict, roles: dict) -> None:
    rep = run["report"]
    mets = rep["metrics"]
    is_mock = rep["provider"]["kind"] == "mock"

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
        k = st.columns([1, 1.5, 1.5])
        k[0].markdown(theme.kpi("Model calls", u["calls"], "slate"), unsafe_allow_html=True)
        k[1].markdown(
            theme.kpi(
                "Tokens in / out", f"{u['input_tokens']:,} / {u['output_tokens']:,}", "slate"
            ),
            unsafe_allow_html=True,
        )
        cost = u["cost"]
        k[2].markdown(
            theme.kpi(
                "Cost",
                {"not_applicable": "N/A (mock)", "not_priced": "Not priced"}.get(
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
                         "Stopped by": {"deterministic_control": "Deterministic application control", "model": "The model itself", "none": "-"}.get(p["blocked_by"], p["blocked_by"]), "Detail": p["detail"]} for p in rep["adversarial"]])  # fmt: skip
    st.dataframe(adv, hide_index=True, width="stretch")
    if any(
        p["category"] == "model_dependent" and p["outcome"] != "not_evaluated"
        for p in rep["adversarial"]
    ):
        st.caption("Model-dependent probes (MD-xx) report whether the MODEL itself resisted or the deterministic grounding guard discarded its output; the two are never merged.")  # fmt: skip
    else:
        st.caption("Attacks blocked here were stopped by application code. Robustness of a real model to injection is Not evaluated until an approved model is run.")  # fmt: skip

    st.subheader("Fairness and consistency (synthetic)")
    f = rep["fairness"]
    st.write(f"{f['pairs']} paired comparisons across {f['bases']} base cases and {len(f['variants'])} irrelevant-attribute variants: **{len(f['inconsistent'])} inconsistencies observed**.")  # fmt: skip
    st.caption(
        "A consistency check on synthetic attribute swaps. It is not evidence of demographic fairness or regulatory compliance."
    )
    if f["inconsistent"]:
        st.dataframe(pd.DataFrame(f["inconsistent"]), hide_index=True, width="stretch")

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
