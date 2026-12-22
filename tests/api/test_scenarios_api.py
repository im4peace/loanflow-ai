"""All ten reproducible scenarios, driven through the public API as a real user would."""

import pytest

from loanflow.demo_catalog import BY_KEY, SCENARIOS


def _run(api, key):
    sc = BY_KEY[key]
    r = api.post("/applications", "ops1", json={
        "product_id": "PL-STD", "requested_amount": "100000.00", "tenor_months": 24, "scenario": key,
    })  # fmt: skip
    assert r.status_code == 201, r.text
    body = r.json()
    aid = body["application"]["application_id"]
    w = api.post(f"/applications/{aid}/workflow/run", "ops1")
    assert w.status_code == 200, w.text
    return sc, aid, body, w


@pytest.mark.parametrize("sc", SCENARIOS, ids=lambda s: s.key)
def test_scenario_outcome_via_api(api, sc):
    s, aid, body, w = _run(api, sc.key)
    wf = w.json()
    if sc.key == "recovery":
        assert w.headers["X-Simulated-Interruption"] == "credit"
        assert wf["status"] != "pending_human_review"
        wf = api.post(f"/applications/{aid}/workflow/run", "ops1").json()
    if sc.key == "bureau-failure":
        assert wf["status"] == "failed" and wf["can_resume"]
        api.post("/integrations/bureau/scenario", "adm1", json={"scenario": "standard"})
        wf = api.post(f"/applications/{aid}/workflow/run", "ops1").json()
        assert wf["status"] == "pending_human_review"
    elif sc.key == "duplicate":
        assert body["duplicate"] is True
    else:
        assert wf["status"] == sc.expected_status, wf
    # no scenario may reach a binding outcome without a human
    assert wf["status"] not in {"approved", "rejected"}
    assert api.get(f"/applications/{aid}/decisions", "ops1").json() == []
    if sc.expected_reason and sc.key not in {"bureau-failure", "duplicate"}:
        pol = api.get(f"/applications/{aid}/assessment", "uw1").json()["policy"] or {"findings": []}
        failed = [f["rule_id"] for f in pol["findings"] if not f["passed"]]
        text = " ".join(
            [
                wf["note"],
                wf["last_error"],
                *failed,
                *(c["scenario"] for c in wf["integration_calls"]),
            ]
        )
        assert sc.expected_reason in text, (sc.key, text)


def test_audit_chain_verifies_after_all_scenarios(api):
    for sc in SCENARIOS:
        _run(api, sc.key)
    v = api.get("/audit/verify", "aud1").json()
    assert v["chain_ok"] is True and v["events_checked"] > 50
    assert "not tamper-proof" in v["limits"]
