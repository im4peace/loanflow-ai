"""Chart builders. Pure functions: data in, Altair spec out (unit-testable without Streamlit)."""

import altair as alt
import pandas as pd

from loanflow.ui import theme

STATUS_COLOURS = {
    "approved": theme.TEAL, "pending_human_review": theme.NAVY_2, "policy_ineligible": theme.RED,
    "rejected": "#8E2B22", "failed": theme.RED, "returned_for_information": theme.AMBER,
}  # fmt: skip
NEUTRAL = "#8696AE"
_AXIS = {
    "labelColor": theme.SLATE,
    "titleColor": theme.SLATE,
    "labelFontSize": 12,
    "titleFontSize": 12,
}


def _cfg(chart: alt.Chart) -> alt.Chart:
    return chart.configure_view(strokeWidth=0).configure_axis(
        **_AXIS, gridColor="#E6EBF2", domainColor="#B8C3D4"
    )


def status_distribution_df(dist: dict[str, int]) -> pd.DataFrame:
    rows = [{"status": k, "label": theme.status_label(k), "count": v} for k, v in dist.items() if v]
    return pd.DataFrame(rows, columns=["status", "label", "count"])


def status_chart(dist: dict[str, int]) -> alt.Chart | None:
    df = status_distribution_df(dist)
    if df.empty:
        return None
    domain = list(df["status"])
    colours = [STATUS_COLOURS.get(s, NEUTRAL) for s in domain]
    ch = (
        alt.Chart(df).mark_bar(cornerRadiusEnd=3, size=22)
        .encode(
            y=alt.Y("label:N", sort="-x", title=None, axis=alt.Axis(labelLimit=260)),
            x=alt.X("count:Q", title="Applications", axis=alt.Axis(tickMinStep=1, format="d")),
            color=alt.Color("status:N", scale=alt.Scale(domain=domain, range=colours), legend=None),
            tooltip=["label", "count"],
        )
    )  # fmt: skip
    text = ch.mark_text(align="left", dx=4, color=theme.SLATE).encode(text="count:Q")
    return _cfg((ch + text).properties(height=alt.Step(34)))


def funnel_chart(funnel: list[dict]) -> alt.Chart | None:
    df = pd.DataFrame(funnel)
    if df.empty or df["count"].sum() == 0:
        return None
    base = alt.Chart(df).encode(
        y=alt.Y("stage:N", sort=None, title=None, axis=alt.Axis(labelLimit=260)),
        x=alt.X("count:Q", title="Applications", axis=alt.Axis(tickMinStep=1, format="d")),
    )
    bars = base.mark_bar(color=theme.NAVY_2, cornerRadiusEnd=3, size=26).encode(
        tooltip=["stage", "count"]
    )
    text = base.mark_text(align="left", dx=4, color=theme.SLATE).encode(text="count:Q")
    return _cfg((bars + text).properties(height=alt.Step(36)))


def duration_chart(per_app: list[dict]) -> alt.Chart | None:
    if not per_app:
        return None
    df = pd.DataFrame(per_app)
    df["application"] = [f"{a[:8]}" for a in df["application_id"]]
    ch = (
        alt.Chart(df).mark_bar(color=theme.TEAL, cornerRadiusEnd=3)
        .encode(
            x=alt.X("application:N", sort=None, title="Application", axis=alt.Axis(labelAngle=-40)),
            y=alt.Y("seconds:Q", title="Seconds (first to last audit event)"),
            tooltip=["application", "seconds"],
        )
        .properties(height=240)
    )  # fmt: skip
    return _cfg(ch)


def agent_chart(by_agent: dict[str, dict[str, int]]) -> alt.Chart | None:
    rows = [{"agent": a.replace("_", " "), "status": s, "count": n}
            for a, per in by_agent.items() for s, n in per.items()]  # fmt: skip
    if not rows:
        return None
    df = pd.DataFrame(rows)
    ch = (
        alt.Chart(df).mark_bar(size=18)
        .encode(
            y=alt.Y("agent:N", title=None, sort="-x", axis=alt.Axis(labelLimit=260)),
            x=alt.X("count:Q", title="Executions", axis=alt.Axis(tickMinStep=1, format="d")),
            color=alt.Color(
                "status:N", title="Result",
                scale=alt.Scale(domain=["succeeded", "failed"], range=[theme.TEAL, theme.RED]),
            ),
            tooltip=["agent", "status", "count"],
        )
        .properties(height=alt.Step(30))
    )  # fmt: skip
    return _cfg(ch)
