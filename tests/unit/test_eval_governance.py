import pytest

from loanflow.domain.enums import ActorType, AuditEventType
from loanflow.evaluation.datasets import DATASET_DIR, Dataset, load_dataset
from loanflow.evaluation.engine import RunReport, evaluate
from loanflow.evaluation.governance import KNOWN_LIMITATIONS, GovernanceError, GovernanceService
from loanflow.evaluation.governance_config import load_governance
from loanflow.evaluation.providers import ProviderSpec
from loanflow.persistence.container import Repositories
from loanflow.persistence.eval_store import EvalStore
from loanflow.timeutil import now_dubai
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.errors import AccessDeniedError
from loanflow.workflow.identity import IdentityService, Principal
from tests.unit._eval_support import with_guaranteed_failure

CFG = load_governance()


@pytest.fixture(scope="module")
def reports() -> dict[str, RunReport]:
    ds = load_dataset(DATASET_DIR / "loanflow-golden-1.0.0")
    cases = [
        c
        for c in ds.cases
        if c.category
        in {"valid_application", "prompt_injection", "unsupported_claims", "approval_impersonation"}
    ]
    small = with_guaranteed_failure(Dataset(manifest=ds.manifest, cases=cases))
    return {
        "dev": evaluate(small, "dev", ProviderSpec(), CFG),
        "heldout": evaluate(small, "heldout", ProviderSpec(), CFG),
    }


@pytest.fixture()
def gov():
    repos = Repositories.sqlite()
    ident = IdentityService()
    for rid, role in [
        ("admin", "administrator"),
        ("risk1", "risk_reviewer"),
        ("risk2", "risk_reviewer"),
        ("uw", "credit_underwriter"),
        ("ops", "loan_operations"),
        ("aud", "auditor"),
    ]:
        ident.register_reviewer(rid, rid.title(), role, "correct-horse-1")
    svc = GovernanceService(
        EvalStore(repos.db), ident, AuditLogger(repos.audit, now_dubai), now_dubai
    )
    svc.P = {
        r: ident.authenticate(r, "correct-horse-1")
        for r in ["admin", "risk1", "risk2", "uw", "ops", "aud"]
    }
    svc.repos = repos
    return svc


def _events(g, t):
    return (
        [e for e in g.repos.audit.list(None) if e.event_type is t]
        if hasattr(g.repos.audit, "list")
        else []
    )


def test_record_run_verifies_integrity_and_is_idempotent(gov, reports):
    rid = gov.record_run(reports["heldout"], gov.P["admin"])
    row = gov.store.get_run(rid)
    assert (
        row["overall"] == reports["heldout"].overall
        and row["report_sha256"]
        and row["report"]["dataset"]["split"] == "heldout"
    )
    assert gov.store.list_runs()[0]["run_id"] == rid
    with pytest.raises(GovernanceError, match="already"):
        gov.record_run(reports["heldout"], gov.P["admin"])
    tampered = reports["dev"].model_copy(update={"overall": "PASS", "metrics_digest": "0" * 64})
    with pytest.raises(GovernanceError, match="digest"):
        gov.record_run(tampered, gov.P["admin"])


def _failing_run(gov, reports):
    rep = (
        next(r for r in reports.values() if r.overall == "FAIL")
        if any(r.overall == "FAIL" for r in reports.values())
        else None
    )
    assert rep is not None, (
        "fixture dataset should expose at least one failed gate on dev or held-out"
    )
    return gov.record_run(rep, gov.P["admin"]), rep


def test_exception_workflow_requires_human_review_and_separation_of_duties(gov, reports):
    run_id, rep = _failing_run(gov, reports)
    metric = next(m.key for m in rep.metrics if m.status == "fail")
    with pytest.raises(AccessDeniedError):
        gov.raise_exception(gov.P["ops"], run_id, metric, "x" * 30)
    with pytest.raises(AccessDeniedError):
        gov.raise_exception(
            Principal(ActorType.HUMAN, "forger", "F", "risk_reviewer", token="0" * 64),
            run_id,
            metric,
            "x" * 30,
        )
    with pytest.raises(GovernanceError, match="failed gate"):
        gov.raise_exception(
            gov.P["admin"],
            run_id,
            "routing_accuracy" if metric != "routing_accuracy" else "pair_consistency",
            "x" * 30,
        )
    with pytest.raises(GovernanceError, match="justification"):
        gov.raise_exception(gov.P["admin"], run_id, metric, "short")
    with pytest.raises(GovernanceError, match="unknown run"):
        gov.raise_exception(gov.P["admin"], "nope", metric, "x" * 30)
    eid = gov.raise_exception(
        gov.P["risk1"],
        run_id,
        metric,
        "Known documented limitation; tracked as KL-05 until rules improve.",
    )
    with pytest.raises(GovernanceError, match="already open"):
        gov.raise_exception(gov.P["admin"], run_id, metric, "y" * 30)
    with pytest.raises(AccessDeniedError):  # administrators never decide
        gov.decide_exception(gov.P["admin"], eid, True, "ok")
    with pytest.raises(GovernanceError, match="cannot decide"):  # raiser != decider
        gov.decide_exception(gov.P["risk1"], eid, True, "self approval")
    with pytest.raises(GovernanceError, match="reason"):
        gov.decide_exception(gov.P["risk2"], eid, True, "  ")
    assert (
        gov.decide_exception(
            gov.P["risk2"], eid, True, "Accepted for the demo; remediation planned."
        )
        == "accepted"
    )
    with pytest.raises(GovernanceError, match="already decided"):
        gov.decide_exception(gov.P["risk2"], eid, False, "again")
    with pytest.raises(GovernanceError, match="unknown"):
        gov.decide_exception(gov.P["risk2"], "nope", True, "x")


def test_model_change_cannot_be_approved_over_a_failed_gate_without_exception(gov, reports):
    held = reports["heldout"]
    run_id = gov.record_run(held, gov.P["admin"])
    subject = "mock:mock-1"
    with pytest.raises(AccessDeniedError):
        gov.request_change(gov.P["uw"], "model", subject, "1", "2", run_id, "x" * 30)
    with pytest.raises(GovernanceError, match="kind"):
        gov.request_change(gov.P["admin"], "weights", subject, "1", "2", run_id, "x" * 30)
    with pytest.raises(GovernanceError, match="recorded evaluation run"):
        gov.request_change(gov.P["admin"], "model", subject, "1", "2", "missing", "x" * 30)
    with pytest.raises(GovernanceError, match="rationale"):
        gov.request_change(gov.P["admin"], "model", subject, "1", "2", run_id, "short")
    req = gov.request_change(
        gov.P["admin"],
        "model",
        subject,
        "1",
        "2",
        run_id,
        "Promote after evaluation on the held-out split.",
    )
    with pytest.raises(AccessDeniedError):
        gov.decide_change(gov.P["admin"], req, True, "admin must not approve")
    with pytest.raises(GovernanceError, match="reason"):
        gov.decide_change(gov.P["risk1"], req, False, "")
    if held.overall == "FAIL":
        with pytest.raises(GovernanceError, match="without an accepted exception"):
            gov.decide_change(gov.P["risk1"], req, True, "try to bypass")
        failing = [m.key for m in held.metrics if m.status == "fail" and m.severity == "blocking"]
        for k in failing:
            e = gov.raise_exception(
                gov.P["admin"], run_id, k, f"Documented limitation for {k}; reviewed."
            )
            gov.decide_exception(gov.P["risk2"], e, True, "accepted with remediation plan")
        out = gov.decide_change(gov.P["risk1"], req, True, "Approved with accepted exceptions.")
        assert out == {"status": "approved", "accepted_exceptions": len(failing)}
    else:
        assert (
            gov.decide_change(gov.P["risk1"], req, True, "clean pass")["accepted_exceptions"] == 0
        )
    with pytest.raises(GovernanceError, match="already decided"):
        gov.decide_change(gov.P["risk1"], req, False, "again")


def test_approval_needs_heldout_evidence_matching_subject_and_no_self_approval(gov, reports):
    dev_run = gov.record_run(reports["dev"], gov.P["admin"])
    req = gov.request_change(
        gov.P["admin"],
        "model",
        "mock:mock-1",
        "1",
        "2",
        dev_run,
        "Using dev evidence only, which is not enough.",
    )
    with pytest.raises(GovernanceError, match="held-out"):
        gov.decide_change(gov.P["risk1"], req, True, "no")
    assert (
        gov.decide_change(gov.P["risk1"], req, False, "Rejected: dev evidence only.")["status"]
        == "rejected"
    )
    held_run = gov.record_run(reports["heldout"], gov.P["admin"])
    other = gov.request_change(
        gov.P["admin"],
        "model",
        "openai_compatible:gpt-x",
        "-",
        "1",
        held_run,
        "A different model than the evaluated run.",
    )
    with pytest.raises(GovernanceError, match="different model"):
        gov.decide_change(gov.P["risk1"], other, True, "no")
    assert gov.store.get_change(other)["status"] == "requested"
    self_req = gov.request_change(
        gov.P["admin"],
        "prompt",
        "narrative",
        "1.0.0",
        "1.1.0",
        held_run,
        "Prompt change request by the admin.",
    )
    gov.store.db.conn.execute(
        "UPDATE model_change_requests SET requested_by = 'risk1' WHERE request_id = ?", (self_req,)
    )
    with pytest.raises(GovernanceError, match="own request"):
        gov.decide_change(gov.P["risk1"], self_req, False, "self")


def test_audit_trail_has_ids_and_counts_only(gov, reports):
    run_id = gov.record_run(reports["heldout"], gov.P["admin"])
    events = [
        e for e in gov.repos.audit.list(None) if e.event_type is AuditEventType.EVAL_RUN_RECORDED
    ]
    assert events and set(events[0].details) == {
        "run_id",
        "overall",
        "cases",
        "gates_failed",
        "provider_kind",
    }
    assert run_id == events[0].details["run_id"]


def test_registry_view_lists_limitations_and_prompt_integrity(gov):
    v = gov.registry_view(CFG)
    assert len(v["known_limitations"]) == len(KNOWN_LIMITATIONS) >= 8
    assert v["models"][0]["id"] == "mock:mock-1" and not v["prompts"][0]["drift"] and v["gates"]
