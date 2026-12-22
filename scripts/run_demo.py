"""Run one synthetic application end-to-end offline (mock LLM, in-memory SQLite).

    python scripts/run_demo.py

Everything here is simulated; no network access, API key or real data is used.
"""

from decimal import Decimal
from pathlib import Path

from loanflow.domain.enums import DecisionOutcome, EmploymentStatus
from loanflow.orchestration.graph import WorkflowEngine
from loanflow.orchestration.services import build_services
from loanflow.persistence.audit_verify import verify_chain
from loanflow.policy.config import load_policy, load_products
from loanflow.synthetic.generator import generate_cases
from loanflow.workflow.case_service import CaseFile

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    policy = load_policy(ROOT / "config" / "policy.default.toml")
    products = load_products(ROOT / "config" / "products.default.toml")
    svc = build_services(policy, products)
    svc.identity.register_reviewer("rev-001", "Demo Reviewer", "loan_officer", "demo-credential-1")

    c = generate_cases(1, products, seed=1)[0]
    case = CaseFile(
        c.applicant.model_copy(update={"employment_status": EmploymentStatus.SALARIED,
            "employer_name": "Demo Holdings LLC", "gross_monthly_income": Decimal("20000.00")}),
        c.application.model_copy(update={"product_id": "PL-STD",
            "requested_amount": Decimal("100000.00"), "tenor_months": 24}),
        c.credit_report.model_copy(update={"credit_score": 720, "missed_payments_12m": 0,
            "existing_monthly_obligations": Decimal("1000.00")}),
        c.income_assessment.model_copy(update={"verified_monthly_income": Decimal("20000.00"),
            "income_stable": True}),
    )  # fmt: skip
    aid = svc.cases.submit(case)
    print(f"application {aid}  [synthetic, simulated]")

    out = WorkflowEngine(svc).run(aid)
    print(f"\nworkflow -> status={out.status.value} checkpoint={out.checkpoint.status}")
    print("steps completed:", ", ".join(out.checkpoint.completed))

    print("\nagent executions")
    for e in svc.repos.executions.list_for_application(aid):
        tokens = e.prompt_tokens + e.completion_tokens
        print(
            f"  {e.agent.value:<22} {e.status.value:<10} retries={e.retry_count} "
            f"tokens={tokens:<4} provider={e.llm_provider}"
        )

    rec = svc.repos.recommendations.latest(aid)
    print(f"\nrecommendation v{rec.version}: {rec.outcome.value} (advisory; human must decide)")
    for line in rec.rationale[-4:]:
        print("   -", line[:110])

    human = svc.identity.authenticate("rev-001", "demo-credential-1")
    d = svc.approval.decide(human, aid, rec.recommendation_id, rec.version,
                            rec.application_fingerprint, DecisionOutcome.APPROVED,
                            "Reviewed evidence and policy findings")  # fmt: skip
    status = svc.repos.applications.get(aid)[0].status.value
    print(f"\nhuman decision by '{d.decided_by}': {d.outcome.value} -> status={status}")

    print("\naudit trail")
    for ev in svc.repos.audit.list(aid):
        kind = ev.event_type.value
        print(f"  #{ev.sequence:<3} {kind:<24} {ev.actor_type.value:<6} {ev.actor_id}")
    v = verify_chain(svc.repos.db)
    print(f"\naudit chain verification: ok={v.ok} events={v.checked} head={v.head_hash[:16]}...")


if __name__ == "__main__":
    main()
