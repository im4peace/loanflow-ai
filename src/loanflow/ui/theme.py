"""Original design system: deep navy chrome, slate surfaces, teal/amber/red semantic colours.

Contrast (WCAG AA, text on its tint): navy #0B1F3A on white 16.6:1; teal #0B6B69 on #DDF3F1 5.6:1;
amber #7A4A00 on #FFF1D6 6.9:1; red #A3201A on #FDE7E5 6.3:1; slate #334155 on #EEF2F7 8.5:1.
Colour is never the only signal: every badge carries a text label."""

from decimal import Decimal
from html import escape

import streamlit as st

NAVY, NAVY_2, INK = "#0B1F3A", "#12325B", "#1B2A41"
TEAL, AMBER, RED = "#0E8C8A", "#C98A00", "#C0392B"
SLATE, MUTED, LINE, SURFACE = "#334155", "#5B6B82", "#D5DDE8", "#F2F5FA"

# status -> (label, text colour, tint)
STATUS = {
    "approved": ("Approved", "#0B6B69", "#DDF3F1"),
    "pending_human_review": ("Pending human review", "#12325B", "#E1EAF8"),
    "policy_ineligible": ("Policy ineligible", "#A3201A", "#FDE7E5"),
    "rejected": ("Declined", "#A3201A", "#FDE7E5"),
    "failed": ("Failed", "#A3201A", "#FDE7E5"),
    "returned_for_information": ("Returned for information", "#7A4A00", "#FFF1D6"),
    "draft": ("Draft", "#334155", "#EEF2F7"),
    "submitted": ("Submitted", "#334155", "#EEF2F7"),
    "validating": ("Validating", "#334155", "#EEF2F7"),
    "assessment_in_progress": ("Assessment in progress", "#334155", "#EEF2F7"),
    "pending_underwriting": ("Pending underwriting", "#334155", "#EEF2F7"),
    "succeeded": ("Succeeded", "#0B6B69", "#DDF3F1"),
    "done": ("Done", "#0B6B69", "#DDF3F1"),
    "running": ("Running", "#12325B", "#E1EAF8"),
    "active": ("Awaiting human", "#12325B", "#E1EAF8"),
    "pending": ("Pending", "#334155", "#EEF2F7"),
    "not_reached": ("Not reached", "#5B6B82", "#F2F5FA"),
    "closed": ("Circuit closed", "#0B6B69", "#DDF3F1"),
    "half_open": ("Half-open", "#7A4A00", "#FFF1D6"),
    "open": ("Circuit open", "#A3201A", "#FDE7E5"),
}

CSS = f"""
<style>
html, body, [class*="css"] {{ font-family: "Segoe UI", "Inter", system-ui, -apple-system, sans-serif; }}
.block-container {{ padding-top: 1.4rem; max-width: 1280px; }}
h1, h2, h3 {{ color: {NAVY}; letter-spacing: -0.01em; }}
h1 {{ font-size: 1.7rem !important; font-weight: 650 !important; }}
[data-testid="stSidebar"] {{ background: {NAVY}; }}
[data-testid="stSidebar"] * {{ color: #E8EEF7; }}
[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"] {{ border-radius: 8px; }}
[data-testid="stSidebar"] a[aria-current="page"] {{ background: {NAVY_2}; }}
[data-testid="stSidebar"] hr {{ border-color: #29476F; }}
[data-testid="stSidebar"] .stButton button {{ background: transparent; border: 1px solid #5C7AA6; color: #fff; }}
.lf-brand {{ display:flex; align-items:center; gap:.6rem; padding:.2rem 0 .6rem 0; }}
.lf-brand .name {{ font-weight:650; font-size:1.15rem; color:#fff; }}
.lf-brand .sub {{ font-size:.72rem; color:#9FB4D3; letter-spacing:.08em; text-transform:uppercase; }}
.lf-banner {{ background:#FFF1D6; color:#7A4A00; border:1px solid #E9C979; border-radius:8px;
  padding:.45rem .8rem; font-size:.82rem; margin-bottom:.9rem; }}
.lf-kpi {{ background:#fff; border:1px solid {LINE}; border-top:3px solid {NAVY_2}; border-radius:10px;
  padding:.8rem 1rem; height:100%; }}
.lf-kpi .v {{ font-size:1.6rem; font-weight:650; color:{NAVY}; line-height:1.1; }}
.lf-kpi .l {{ font-size:.78rem; color:{MUTED}; text-transform:uppercase; letter-spacing:.05em; }}
.lf-kpi.teal {{ border-top-color:{TEAL}; }} .lf-kpi.amber {{ border-top-color:{AMBER}; }}
.lf-kpi.red {{ border-top-color:{RED}; }} .lf-kpi.slate {{ border-top-color:#8696AE; }}
.lf-badge {{ display:inline-block; padding:.12rem .55rem; border-radius:999px; font-size:.78rem;
  font-weight:600; white-space:nowrap; }}
.lf-card {{ background:#fff; border:1px solid {LINE}; border-radius:10px; padding:.9rem 1.1rem; margin-bottom:.8rem; }}
.lf-card h4 {{ margin:0 0 .4rem 0; color:{NAVY}; font-size:.95rem; }}
.lf-note {{ color:{MUTED}; font-size:.82rem; }}
.lf-stage-row {{ display:flex; gap:.5rem; flex-wrap:wrap; align-items:stretch; margin:.4rem 0 1rem 0; }}
.lf-stage {{ flex:1 1 140px; border:1px solid {LINE}; border-radius:10px; padding:.6rem .7rem; background:#fff;
  min-width:140px; }}
.lf-stage .t {{ font-weight:600; font-size:.85rem; color:{NAVY}; }}
.lf-stage.done {{ border-left:4px solid {TEAL}; }} .lf-stage.failed {{ border-left:4px solid {RED}; }}
.lf-stage.running, .lf-stage.active {{ border-left:4px solid {NAVY_2}; background:#F5F8FD; }}
.lf-stage.pending, .lf-stage.not_reached {{ border-left:4px solid #B8C3D4; color:{MUTED}; }}
.lf-parallel {{ border:1px dashed #8EA3C2; border-radius:12px; padding:.4rem .5rem; flex:2 1 300px; }}
.lf-parallel .cap {{ font-size:.7rem; color:{MUTED}; text-transform:uppercase; letter-spacing:.06em; }}
.lf-tl {{ border-left:2px solid {LINE}; margin-left:.4rem; padding-left:1rem; }}
.lf-tl .e {{ margin-bottom:.55rem; position:relative; }}
.lf-tl .e:before {{ content:""; position:absolute; left:-1.37rem; top:.35rem; width:.55rem; height:.55rem;
  border-radius:50%; background:{NAVY_2}; }}
.lf-tl .when {{ font-size:.74rem; color:{MUTED}; }}
.lf-warn {{ background:#FFF1D6; border-left:4px solid {AMBER}; padding:.5rem .8rem; border-radius:6px; color:#4D2F00; }}
.lf-ok {{ background:#DDF3F1; border-left:4px solid {TEAL}; padding:.5rem .8rem; border-radius:6px; color:#074746; }}
.lf-bad {{ background:#FDE7E5; border-left:4px solid {RED}; padding:.5rem .8rem; border-radius:6px; color:#6E1511; }}
.lf-ai {{ background:#F2F5FA; border:1px dashed #8EA3C2; border-radius:10px; padding:.7rem .9rem; }}
.lf-ai .tag {{ font-size:.72rem; font-weight:700; color:{MUTED}; text-transform:uppercase; letter-spacing:.06em; }}
</style>
"""

LOGO = (
    '<svg width="34" height="34" viewBox="0 0 34 34" xmlns="http://www.w3.org/2000/svg" role="img" '
    'aria-label="LoanFlow AI"><rect width="34" height="34" rx="8" fill="#12325B"/>'
    '<path d="M8 22 L14 14 L19 19 L26 9" stroke="#3CC6C1" stroke-width="2.6" fill="none" '
    'stroke-linecap="round" stroke-linejoin="round"/><circle cx="26" cy="9" r="2.4" fill="#3CC6C1"/>'
    '<rect x="8" y="25" width="18" height="2.2" rx="1.1" fill="#9FB4D3"/></svg>'
)


def inject() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def badge(status: str, label: str | None = None) -> str:
    text, fg, bg = STATUS.get(status, (status.replace("_", " ").title(), "#334155", "#EEF2F7"))
    return (
        f'<span class="lf-badge" style="color:{fg};background:{bg}">{escape(label or text)}</span>'
    )


def status_label(status: str) -> str:
    return STATUS.get(status, (status.replace("_", " ").title(),))[0]


def kpi(label: str, value, tone: str = "", help_: str = "") -> str:
    tip = f' title="{escape(help_)}"' if help_ else ""
    return (f'<div class="lf-kpi {tone}"{tip}><div class="l">{escape(label)}</div>'
            f'<div class="v">{escape(str(value))}</div></div>')  # fmt: skip


def banner(
    text: str = "DEMONSTRATION ONLY - simulated banking, synthetic data, illustrative policy.",
) -> None:
    st.markdown(
        f'<div class="lf-banner"><b>SIMULATED</b> &middot; {escape(text)}</div>',
        unsafe_allow_html=True,
    )


def card(title: str, body_html: str) -> None:
    st.markdown(
        f'<div class="lf-card"><h4>{escape(title)}</h4>{body_html}</div>', unsafe_allow_html=True
    )


def ratio_pct(value) -> str:
    try:
        return f"{Decimal(str(value)) * 100:.1f}%"
    except (TypeError, ValueError, ArithmeticError):
        return "-"


def aed(value) -> str:
    try:
        return f"AED {Decimal(str(value)):,.2f}"  # display only; amounts are computed server-side
    except (TypeError, ValueError, ArithmeticError):
        return "-"


def page_header(title: str, subtitle: str = "") -> None:
    st.title(title)
    if subtitle:
        st.caption(subtitle)
    banner()
