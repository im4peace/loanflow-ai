"""Reusable rendering helpers. Every dynamic value is HTML-escaped before it reaches markdown."""

from html import escape

import streamlit as st

from loanflow.ui import theme


def stage_tracker(pipeline: list[dict]) -> str:
    """Pipeline boxes; the verification stage is drawn as a dashed parallel group of four calls."""
    out = ['<div class="lf-stage-row">']
    for p in pipeline:
        cls = escape(p["state"])
        label = escape(p["label"])
        if p["parallel"]:
            inner = "".join(
                f'<div class="lf-stage {cls}" style="min-width:110px"><div class="t">{escape(a)}</div></div>'
                for a in ("Identity", "Screening", "Bureau", "Income")
            )
            out.append(f'<div class="lf-parallel"><div class="cap">Runs in parallel - {theme.badge(p["state"])}</div>'
                       f'<div class="lf-stage-row" style="margin:.3rem 0 0 0">{inner}</div></div>')  # fmt: skip
        else:
            out.append(
                f'<div class="lf-stage {cls}"><div class="t">{label}</div>{theme.badge(p["state"])}</div>'
            )
    out.append("</div>")
    return "".join(out)


def timeline(entries: list[dict], limit: int | None = None) -> str:
    rows = []
    for e in entries[-limit:] if limit else entries:
        who = f"{e['actor_type']}:{e['actor_id']}"
        rows.append(f'<div class="e"><div class="when">#{e["sequence"]} &middot; {escape(e["timestamp"][:19].replace("T", " "))}'
                    f" &middot; {escape(who)}</div><div>{escape(e['summary'])}</div></div>")  # fmt: skip
    return f'<div class="lf-tl">{"".join(rows)}</div>' if rows else "<i>No events.</i>"


def reasons(assessment: dict | None, wf: dict) -> list[tuple[str, str]]:
    """(kind, text) pairs: why a case failed, was referred, blocked or returned."""
    out: list[tuple[str, str]] = []
    pol = (assessment or {}).get("policy") or {}
    for f in pol.get("findings", []):
        if not f["passed"]:
            out.append(
                ("block" if f["severity"] == "hard" else "refer", f"{f['rule_id']}: {f['message']}")
            )
    if wf.get("note"):
        out.append(("refer", wf["note"]))
    if wf.get("last_error"):
        out.append(("fail", wf["last_error"]))
    return out


def show_reasons(items: list[tuple[str, str]]) -> None:
    css = {"block": "lf-bad", "fail": "lf-bad", "refer": "lf-warn"}
    for kind, text in items:
        st.markdown(
            f'<div class="{css[kind]}" style="margin-bottom:.35rem">{escape(text)}</div>',
            unsafe_allow_html=True,
        )
