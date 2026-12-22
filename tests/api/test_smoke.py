def test_scenario_one_end_to_end(api):
    r = api.post("/applications", "ops1", json={"product_id": "PL-STD", "requested_amount": "100000.00",
                 "tenor_months": 24, "scenario": "eligible"})  # fmt: skip
    assert r.status_code == 201, r.text
    aid = r.json()["application"]["application_id"]
    w = api.post(f"/applications/{aid}/workflow/run", "ops1")
    assert w.status_code == 200, w.text
    assert w.json()["status"] == "pending_human_review"
    rec = api.get(f"/applications/{aid}/recommendations", "uw1").json()[0]["recommendation"]
    d = api.post(f"/applications/{aid}/decisions", "uw1", json={
        "recommendation_id": rec["recommendation_id"], "recommendation_version": rec["version"],
        "application_fingerprint": rec["application_fingerprint"], "outcome": "approved",
        "reason": "Meets policy; reviewed evidence."})  # fmt: skip
    assert d.status_code == 201, d.text
    assert d.json()["decided_by"] == "Uw1"
