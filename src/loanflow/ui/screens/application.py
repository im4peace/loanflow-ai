import uuid
from datetime import date

import pandas as pd
import streamlit as st

from loanflow.ui import theme
from loanflow.ui.client import ApiClient, ApiError

PURPOSES = ["personal", "education", "medical", "home_improvement", "debt_consolidation"]


def _calc_panel(api: ApiClient, product: dict, amount, tenor, rate) -> None:
    try:
        c = api.calculate(product["product_id"], str(amount), int(tenor), str(rate))
    except ApiError as exc:
        st.error(str(exc))
        return
    a, b, d = st.columns(3)
    a.markdown(
        theme.kpi("Monthly repayment", theme.aed(c["monthly_repayment"]), "teal"),
        unsafe_allow_html=True,
    )
    b.markdown(
        theme.kpi("Total repayment", theme.aed(c["total_repayment"]), "slate"),
        unsafe_allow_html=True,
    )
    d.markdown(
        theme.kpi("Total interest", theme.aed(c["total_interest"]), "slate"), unsafe_allow_html=True
    )
    for p in c["problems"]:
        st.markdown(
            f'<div class="lf-warn">Outside product limits: {p}</div>', unsafe_allow_html=True
        )
    st.caption(f"{c['label']}. Method: {c['rate_method']}. Computed by the same deterministic Decimal "
               "engine the policy checks use.")  # fmt: skip
    with st.expander("Repayment schedule"):
        st.dataframe(pd.DataFrame(c["schedule"]), hide_index=True, width="stretch")


def _tracker(api: ApiClient, aid: str, can_run: bool) -> None:
    app = api.application(aid)
    wf = api.workflow(aid)
    st.markdown(
        f"**Application** `{aid}` &nbsp; {theme.badge(app['status'])}", unsafe_allow_html=True
    )
    st.caption(f"{app['applicant_name']} ({app['applicant_ref']}) - {theme.aed(app['requested_amount'])} over "
               f"{app['tenor_months']} months - current stage: {wf['stage']}")  # fmt: skip
    cols = st.columns([1, 1, 1, 3])
    if can_run and cols[0].button("Run workflow", type="primary", key=f"run-{aid}",
                                  disabled=not (wf["can_resume"] or app["status"] == "submitted")):  # fmt: skip
        try:
            api.run_workflow(aid)
            st.rerun()
        except ApiError as exc:
            st.error(str(exc))
    if cols[1].button("Refresh", key=f"ref-{aid}"):
        st.rerun()
    if wf["checkpoint_status"]:
        st.caption(
            f"Checkpoint: {wf['checkpoint_status']} - completed steps: {', '.join(wf['completed_steps']) or 'none'}"
        )
    if wf["last_error"]:
        st.markdown(f'<div class="lf-bad">Last error: {wf["last_error"]}. The case failed safely; it can be '
                    "resumed once the cause is fixed.</div>", unsafe_allow_html=True)  # fmt: skip
    if wf["note"]:
        st.markdown(f'<div class="lf-warn">{wf["note"]}</div>', unsafe_allow_html=True)
    if app["status"] == "pending_human_review":
        st.markdown('<div class="lf-ok">Ready for human review. Open the <b>Underwriting workbench</b>.</div>',
                    unsafe_allow_html=True)  # fmt: skip


def render(api: ApiClient, user: dict) -> None:
    theme.page_header(
        "Loan application", "Simulated personal-finance origination. Synthetic applicants only."
    )
    can_create = "app:create" in user["capabilities"]
    if not can_create:
        st.info(
            f"Your role ({user['role_label']}) cannot create applications. Sign in as a Loan Operations User."
        )
    products = api.products()
    by_id = {p["product_id"]: p for p in products}
    if "idem" not in st.session_state:
        st.session_state["idem"] = uuid.uuid4().hex

    st.subheader("1. Applicant")
    mode = st.radio("Applicant", ["Create a synthetic applicant", "Select an existing synthetic applicant"],
                    horizontal=True, label_visibility="collapsed")  # fmt: skip
    applicant_id, applicant = None, None
    if mode.startswith("Select"):
        existing = api.applicants()
        if not existing:
            st.info("No synthetic applicants exist yet. Create one first.")
        else:
            pick = st.selectbox("Synthetic applicant", existing,
                                format_func=lambda a: f"{a['full_name']} ({a['national_id_ref']}) - "
                                f"{theme.aed(a['gross_monthly_income'])}/month")  # fmt: skip
            applicant_id = pick["applicant_id"]
    else:
        c1, c2 = st.columns(2)
        name = c1.text_input("Full name (synthetic)", "Layla Demo Applicant", max_chars=120)
        nat = c2.text_input("Nationality", "Emirati")
        c3, c4 = st.columns(2)
        dob = c3.date_input(
            "Date of birth", date(1990, 6, 1), min_value=date(1940, 1, 1), max_value=date.today()
        )
        emp = c4.text_input("Employer (synthetic)", "Demo Holdings LLC")
        income = st.number_input(
            "Gross monthly income (AED)", min_value=0.0, value=20000.0, step=500.0, format="%.2f"
        )
        applicant = {"full_name": name, "date_of_birth": dob.isoformat(), "nationality": nat,
                     "employment_status": "salaried", "employer_name": emp or None,
                     "gross_monthly_income": f"{income:.2f}"}  # fmt: skip
        st.caption("A SYN- reference is generated. Never enter real personal data.")

    st.subheader("2. Loan")
    pid = st.selectbox("Product", list(by_id), format_func=lambda i: f"{by_id[i]['name']} ({i})")
    prod = by_id[pid]
    c1, c2, c3 = st.columns(3)
    amount = c1.number_input("Requested amount (AED)", min_value=1000.0, value=100000.0, step=5000.0, format="%.2f",
                             help=f"Product range {prod['min_amount']} - {prod['max_amount']}")  # fmt: skip
    tenor = c2.number_input("Tenor (months)", min_value=1, max_value=600, value=24, step=1)
    rate = c3.number_input("Illustrative annual rate (%)", min_value=0.0, max_value=100.0,
                           value=float(prod["annual_rate_pct"]), step=0.25, format="%.2f",
                           help="Used by the calculator only. Policy evaluation always uses the configured product rate.")  # fmt: skip
    c4, c5 = st.columns(2)
    purpose = c4.selectbox("Purpose", PURPOSES, format_func=lambda x: x.replace("_", " ").title())
    obligations = c5.number_input("Existing monthly obligations (AED, synthetic)", min_value=0.0, value=0.0,
                                  step=250.0, format="%.2f")  # fmt: skip
    _calc_panel(api, prod, f"{amount:.2f}", tenor, f"{rate:.2f}")

    st.subheader("3. Documents")
    gen = st.checkbox(
        "Generate the matching SYNTHETIC salary certificate and identity card", value=True
    )
    st.caption(
        "Or upload your own synthetic PDFs after submitting (the files are checked for type, size and content)."
    )

    st.subheader("4. Submit")
    if st.button(
        "Submit application",
        type="primary",
        disabled=not can_create or (mode.startswith("Select") and not applicant_id),
    ):
        body = {"product_id": pid, "requested_amount": f"{amount:.2f}", "tenor_months": int(tenor),
                "purpose": purpose, "existing_obligations": f"{obligations:.2f}", "synthetic_documents": gen}  # fmt: skip
        body["applicant_id" if applicant_id else "applicant"] = applicant_id or applicant
        try:
            res = api.create_application(body, st.session_state["idem"])
        except ApiError as exc:
            msg = str(exc) + ("".join(f"\n- {d['field']}: {d['issue']}" for d in exc.details))
            st.error(msg)
        else:
            st.session_state["last_app"] = res["application"]["application_id"]
            st.session_state["idem"] = uuid.uuid4().hex
            (st.warning if res["duplicate"] else st.success)(res["note"])

    aid = st.session_state.get("last_app")
    if aid:
        st.divider()
        st.subheader("Submission and status tracking")
        _tracker(api, aid, "app:run" in user["capabilities"])
        st.markdown("**Documents**")
        docs = api.documents(aid)
        if docs:
            st.dataframe(
                pd.DataFrame(docs)[["safe_name", "size_bytes", "sha256", "uploaded_at"]],
                hide_index=True,
                width="stretch",
            )
        else:
            st.caption("No documents yet.")
        if "doc:upload" in user["capabilities"]:
            up = st.file_uploader(
                "Upload a synthetic PDF (max 1 MiB)", type=["pdf"], key=f"up-{aid}-{len(docs)}"
            )
            if up is not None:
                try:
                    api.upload_document(aid, up.name, up.getvalue())
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))
            if st.button("Generate synthetic documents", key=f"gen-{aid}"):
                try:
                    api.synthetic_documents(aid)
                    st.rerun()
                except ApiError as exc:
                    st.error(str(exc))
