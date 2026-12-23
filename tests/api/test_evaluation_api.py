import hashlib
import json

import pytest

from loanflow.evaluation.engine import RunReport
from loanflow.workflow.identity import SYSTEM
from tests.api.conftest import Api


@pytest.fixture()
def api(client, state, heldout_report):
    state.governance.record_run(heldout_report, SYSTEM)
    return Api(client)


def test_read_access_by_role(api, heldout_report):
    assert api.get("/evaluations", "ops1").status_code == 403
    assert api.c.get("/api/v1/evaluations").status_code == 401
    for u in ("uw1", "risk1", "aud1", "adm1"):
        r = api.get("/evaluations", u)
        assert r.status_code == 200 and r.json()["items"][0]["run_id"] == heldout_report.run_id
        assert r.json()["external_model_evaluated"] is False
    assert api.get("/governance/registry", "ops1").status_code == 403


def test_latest_get_and_export(api, heldout_report):
    r = api.get("/evaluations/latest", "aud1", params={"provider_kind": "mock", "split": "heldout"})
    assert (
        r.status_code == 200
        and r.json()["report"]["metrics_digest"] == heldout_report.metrics_digest
    )
    assert (
        api.get("/evaluations/latest", "aud1", params={"provider_kind": "ollama"}).status_code
        == 404
    )
    assert api.get("/evaluations/latest", "aud1", params={"split": "bogus"}).status_code == 422
    assert api.get("/evaluations/nope", "aud1").status_code == 404
    ex = api.get(f"/evaluations/{heldout_report.run_id}/export", "aud1")
    assert ex.headers["x-report-sha256"] == hashlib.sha256(ex.content).hexdigest()
    assert (
        RunReport.model_validate(json.loads(ex.content)).metrics_digest
        == heldout_report.metrics_digest
    )


def test_exceptions_flow_never_hides_a_failure(api, heldout_report):
    rid = heldout_report.run_id
    failed = next(m.key for m in heldout_report.metrics if m.status == "fail")
    body = {
        "metric_key": failed,
        "justification": "Known limitation KL-05; remediation planned for Phase 6.",
    }
    assert api.post(f"/evaluations/{rid}/exceptions", "ops1", json=body).status_code == 403
    assert (
        api.post(
            f"/evaluations/{rid}/exceptions",
            "adm1",
            json={**body, "metric_key": "pair_consistency"},
        ).status_code
        == 422
    )
    r = api.post(f"/evaluations/{rid}/exceptions", "adm1", json=body)
    assert r.status_code == 201 and r.json()["run_overall_unchanged"] is True
    eid = r.json()["exception_id"]
    assert (
        api.post(
            f"/evaluations/exceptions/{eid}/decision", "adm1", json={"accept": True, "reason": "ok"}
        ).status_code
        == 403
    )
    assert (
        api.post(
            f"/evaluations/exceptions/{eid}/decision", "uw1", json={"accept": True, "reason": "ok"}
        ).status_code
        == 403
    )
    forged = {"accept": True, "reason": "ok", "decided_by": "someone-else"}
    assert (
        api.post(f"/evaluations/exceptions/{eid}/decision", "risk1", json=forged).status_code == 422
    )  # reviewer is never taken from the body
    assert api.post(
        f"/evaluations/exceptions/{eid}/decision",
        "risk1",
        json={"accept": True, "reason": "Accepted for the demo."},
    ).json() == {"status": "accepted"}
    assert (
        api.post(
            f"/evaluations/exceptions/{eid}/decision",
            "risk1",
            json={"accept": False, "reason": "again"},
        ).status_code
        == 422
    )
    assert api.get(f"/evaluations/{rid}", "aud1").json()["overall"] == "FAIL"  # still FAIL
    items = api.get("/evaluations/exceptions", "aud1", params={"run_id": rid}).json()["items"]
    assert items[0]["status"] == "accepted" and items[0]["decided_by"] == "risk1"


def test_model_change_needs_evidence_and_the_right_people(api, heldout_report):
    rid = heldout_report.run_id
    body = {
        "kind": "model",
        "subject_id": "mock:mock-1",
        "from_version": "1",
        "to_version": "2",
        "run_id": rid,
        "rationale": "Promote after the held-out evaluation completed.",
    }
    assert (
        api.post("/governance/model-changes", "risk1", json=body).status_code == 403
    )  # risk reviewers decide, not request
    assert (
        api.post("/governance/model-changes", "adm1", json={**body, "kind": "weights"}).status_code
        == 422
    )
    req = api.post("/governance/model-changes", "adm1", json=body).json()["request_id"]
    d = {"approve": True, "reason": "attempt"}
    assert (
        api.post(f"/governance/model-changes/{req}/decision", "adm1", json=d).status_code == 403
    )  # admins never approve
    assert api.post(f"/governance/model-changes/{req}/decision", "uw1", json=d).status_code == 403
    blocked = api.post(f"/governance/model-changes/{req}/decision", "risk1", json=d)
    assert blocked.status_code == 422 and blocked.json()["error"]["code"] == "GOVERNANCE_REFUSED"
    assert "without an accepted exception" in blocked.json()["error"]["message"]
    done = api.post(
        f"/governance/model-changes/{req}/decision",
        "risk1",
        json={"approve": False, "reason": "Rejected: gates failed."},
    )
    assert done.json() == {"status": "rejected", "accepted_exceptions": 0}
    assert (
        api.get("/governance/registry", "aud1").json()["change_requests"][0]["status"] == "rejected"
    )


def test_registry_and_no_run_endpoint(api, client):
    reg = api.get("/governance/registry", "aud1").json()
    assert (
        reg["models"][0]["id"] == "mock:mock-1"
        and reg["prompts"][0]["drift"] is False
        and len(reg["known_limitations"]) >= 8
    )
    paths = client.get("/api/v1/openapi.json").json()["paths"]
    assert "/api/v1/evaluations" in paths and not [
        p for p in paths if "/evaluations" in p and p.endswith("/run")
    ]


def test_denials_are_audited(api, state):
    api.get("/evaluations", "ops1")
    assert any(e.event_type.value == "access_denied" for e in state.svc.repos.audit.list(None))


def test_remediation_endpoint_rbac_and_derived_status(api):
    assert api.get("/governance/remediation", "ops1").status_code == 403
    assert api.c.get("/api/v1/governance/remediation").status_code == 401
    r = api.get("/governance/remediation", "aud1")
    assert r.status_code == 200
    items = {d["id"]: d for d in r.json()["defects"]}
    assert {
        "DEF-01",
        "DEF-02",
        "DEF-03",
        "DEF-04",
        "OPEN-01",
        "OPEN-02",
        "OPEN-03",
        "OPEN-04",
        "OPEN-05",
        "OPEN-06",
    } <= set(items)
    assert (
        items["DEF-01"]["regression_check"] == "not recorded"
    )  # only a 2.0.0 regression run can verify a fix
    assert r.json()[
        "run_roles"
    ]  # committed runs are described, whether or not they are stored here
    assert api.post("/governance/remediation", "adm1", json={}).status_code in (
        404,
        405,
    )  # read-only
