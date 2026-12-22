"""Endpoint behaviour beyond the scenarios: dashboards, monitoring, audit, reference data, users."""

from tests.api.conftest import PW

APP = {"product_id": "PL-STD", "requested_amount": "100000.00", "tenor_months": 24,
       "scenario": "eligible"}  # fmt: skip
FORM = {"product_id": "PL-STD", "requested_amount": "80000.00", "tenor_months": 36,
        "existing_obligations": "1500.00", "synthetic_documents": False,
        "applicant": {"full_name": "Form Person", "date_of_birth": "1988-03-04", "nationality": "Emirati",
                      "gross_monthly_income": "25000.00", "employer_name": "Acme LLC"}}  # fmt: skip


def test_form_flow_with_generated_documents(api):
    r = api.post("/applications", "ops1", json=FORM)
    assert r.status_code == 201, r.text
    aid = r.json()["application"]["application_id"]
    assert api.get(f"/applications/{aid}/documents", "ops1").json() == []
    docs = api.post(f"/applications/{aid}/documents/synthetic", "ops1")
    assert docs.status_code == 201 and len(docs.json()) == 2
    assert api.post(f"/applications/{aid}/documents/synthetic", "ops1").json() == []  # idempotent
    w = api.post(f"/applications/{aid}/workflow/run", "ops1").json()
    assert w["status"] == "pending_human_review"
    stages = {p["key"]: p["state"] for p in w["pipeline"]}
    assert stages["human_review"] == "active" and stages["verification"] == "done"
    a = api.get(f"/applications/{aid}/assessment", "uw1").json()
    assert a["credit_report"]["credit_score"] and a["policy"]["policy_version"]
    assert a["bureau_disclaimer"].startswith("SYNTHETIC")
    assert a["schedule"] and a["monthly_repayment"]
    assert a["narratives"][0]["verified"] is False
    t = api.get(f"/applications/{aid}/timeline", "uw1").json()
    assert [e["sequence"] for e in t] == sorted(e["sequence"] for e in t)
    assert any(e["event_type"] == "state_transition" for e in t)
    rec = api.get(f"/applications/{aid}/recommendations", "uw1").json()[0]
    assert rec["is_current"] and rec["recommendation"]["requires_human_decision"] is True


def test_applicant_selection_and_validation(api):
    assert api.post("/applications", "ops1", json=FORM).status_code == 201
    apps = api.get("/applicants", "ops1").json()
    assert apps and apps[0]["national_id_ref"].startswith("SYN-") and apps[0]["is_synthetic"]
    assert api.get("/applicants", "ops1", params={"q": "form"}).json()
    assert api.get("/applicants", "ops1", params={"q": "zzzz"}).json() == []
    body = {**FORM}
    del body["applicant"]
    body["applicant_id"] = apps[0]["applicant_id"]
    body["requested_amount"] = "90000.00"
    assert api.post("/applications", "ops1", json=body).status_code == 201
    assert (
        api.post(
            "/applications",
            "ops1",
            json={**body, "applicant_id": "00000000-0000-0000-0000-000000000009"},
        ).status_code
        == 404
    )
    assert (
        api.post("/applications", "ops1", json={**body, "applicant": FORM["applicant"]}).status_code
        == 422
    )
    assert api.post("/applications", "ops1", json={**body, "product_id": "NOPE"}).status_code == 422
    assert api.post("/applications", "ops1", json={**body, "scenario": "nope"}).status_code == 422
    bad = {**FORM, "applicant": {**FORM["applicant"], "full_name": "<script>alert(1)</script>"}}
    assert api.post("/applications", "ops1", json=bad).status_code == 422


def test_calculator_and_products(api):
    prods = api.get("/products", "ops1").json()
    assert prods and "ILLUSTRATIVE" in prods[0]["label"]
    r = api.post("/calculator", "ops1", json={"product_id": "PL-STD", "requested_amount": "100000.00",
                                              "tenor_months": 24}).json()  # fmt: skip
    assert r["monthly_repayment"] and r["within_product_limits"] and len(r["schedule"]) == 24
    assert "ILLUSTRATIVE" in r["label"]
    over = api.post("/calculator", "ops1", json={"product_id": "PL-STD", "requested_amount": "99999999.00",
                                                 "tenor_months": 24}).json()  # fmt: skip
    assert not over["within_product_limits"] and over["problems"]
    assert api.post("/calculator", "ops1", json={"product_id": "X", "requested_amount": "1.00",
                                                 "tenor_months": 2}).status_code == 422  # fmt: skip
    zero = api.post("/calculator", "ops1", json={"product_id": "PL-STD", "requested_amount": "0",
                                                 "tenor_months": 12})  # fmt: skip
    assert zero.status_code == 422


def test_dashboard_metrics_are_computed_from_records(api):
    empty = api.get("/dashboard/metrics", "aud1").json()
    assert empty["kpis"]["total"] == 0 and empty["processing"]["avg_seconds"] is None
    for key in ("eligible", "high-debt", "identity-mismatch"):
        aid = api.post("/applications", "ops1", json={**APP, "scenario": key}).json()[
            "application"
        ]["application_id"]
        api.post(f"/applications/{aid}/workflow/run", "ops1")
    m = api.get("/dashboard/metrics", "aud1").json()
    k = m["kpis"]
    assert k["total"] == 3 and k["pending_human_review"] == 1 and k["policy_ineligible"] == 1
    assert k["returned_for_information"] == 1 and sum(m["status_distribution"].values()) == 3
    assert m["processing"]["measured_applications"] == 3 and m["processing"]["avg_seconds"] >= 0
    assert m["agent_executions"]["total"] > 0 and m["agent_executions"]["failed"] == 0
    assert {i["key"] for i in m["integrations"]} == {"identity", "screening", "bureau", "income"}
    assert m["recent_activity"] and "Not production performance" in m["note"]
    assert m["funnel"][0]["count"] == 3
    own = api.get("/dashboard/metrics", "ops1").json()
    assert own["recent_activity"] == []  # audit feed is limited to audit-capable roles


def test_agent_execution_and_integration_listings(api):
    aid = api.post("/applications", "ops1", json=APP).json()["application"]["application_id"]
    api.post(f"/applications/{aid}/workflow/run", "ops1")
    ex = api.get("/agents/executions", "uw1", params={"application_id": aid}).json()
    assert ex["total"] >= 5 and all("llm_mode" in e for e in ex["items"])
    assert any("mock" in e["llm_mode"] or "deterministic" in e["llm_mode"] for e in ex["items"])
    assert (
        api.get("/agents/executions", "uw1", params={"agent": "underwriting"}).json()["total"] == 1
    )
    assert api.get("/agents/executions", "uw1", params={"status": "failed"}).json()["total"] == 0
    assert api.get("/agents/executions", "ops1").json()["total"] == ex["total"]
    assert api.get("/agents/executions", "ops2").json()["total"] == 0
    assert api.get("/agents/executions", "ops2", params={"application_id": aid}).status_code == 404
    calls = api.get("/integrations/calls", "uw1", params={"application_id": aid}).json()
    assert calls["total"] == 4 and all(c["response_code"] == 200 for c in calls["items"])
    assert (
        api.get("/integrations/calls", "uw1", params={"adapter": "credit_bureau"}).json()["total"]
        == 1
    )
    assert api.get("/integrations/calls", "ops2").json()["total"] == 0
    st = api.get("/integrations/status", "uw1").json()
    assert "SIMULATED" in st["label"] and len(st["integrations"]) == 5
    assert all(i["simulated"] for i in st["integrations"])
    bureau = next(i for i in st["integrations"] if i["key"] == "bureau")
    assert bureau["availability_pct"] == 100.0 and bureau["breaker_state"] == "closed"


def test_integration_failure_is_visible_and_recoverable(api):
    api.post("/integrations/bureau/scenario", "adm1", json={"scenario": "service_unavailable"})
    aid = api.post("/applications", "ops1", json={**APP, "scenario": "eligible"}).json()[
        "application"
    ]["application_id"]
    w = api.post(f"/applications/{aid}/workflow/run", "ops1").json()
    assert w["status"] == "failed"
    bad = [c for c in w["integration_calls"] if c["status"] != "succeeded"][0]
    assert bad["response_code"] == 503 and bad["failure_reason"] and bad["retry_count"] >= 1
    st = api.get("/integrations/status", "uw1").json()["integrations"]
    assert next(i for i in st if i["key"] == "bureau")["failed"] >= 1
    assert (
        api.post("/integrations/bureau/scenario", "adm1", json={"scenario": "bogus"}).status_code
        == 422
    )
    assert (
        api.post(
            "/integrations/mainframe/scenario", "adm1", json={"scenario": "standard"}
        ).status_code
        == 404
    )
    api.post("/integrations/bureau/scenario", "adm1", json={"scenario": "standard"})
    assert (
        api.post(f"/applications/{aid}/workflow/run", "ops1").json()["status"]
        == "pending_human_review"
    )


def test_demo_mode_can_be_disabled(api, state):
    state.config.demo_mode = False
    assert api.post("/applications", "ops1", json=APP).status_code == 403
    assert (
        api.post("/integrations/bureau/scenario", "adm1", json={"scenario": "standard"}).status_code
        == 403
    )
    assert api.get("/demo/scenarios", "ops1").json()["enabled"] is False
    assert api.get("/health", None).json()["demo_mode"] is False


def test_demo_scenarios_catalogue(api):
    s = api.get("/demo/scenarios", "ops1").json()["scenarios"]
    assert [x["number"] for x in s] == list(range(1, 11))


def test_audit_endpoints_and_export(api, tmp_path):
    aid = api.post("/applications", "ops1", json=APP).json()["application"]["application_id"]
    api.post(f"/applications/{aid}/workflow/run", "ops1")
    ev = api.get("/audit/events", "aud1", params={"application_id": aid}).json()
    assert ev["total"] >= 5
    assert (
        api.get("/audit/events", "aud1", params={"event_type": "login_succeeded"}).json()["total"]
        >= 1
    )
    assert api.get("/audit/events", "aud1", params={"actor_type": "agent"}).json()["total"] >= 1
    assert api.get("/audit/events", "aud1", params={"q": "ops1"}).json()["total"] >= 1
    assert api.get("/audit/events", "aud1", params={"q": "%"}).json()["total"] == 0  # LIKE escaped
    csv_text = api.get("/audit/export", "aud1").text
    assert (
        csv_text.startswith("sequence,timestamp,event_type")
        and "details" not in csv_text.splitlines()[0]
    )
    assert api.get("/audit/export", "ops1").status_code == 403
    v0 = api.get("/audit/verify", "aud1").json()
    assert v0["checkpoint"]["configured"] and v0["checkpoint"]["ok"] is True
    assert api.post("/audit/checkpoint", "aud1").status_code == 403  # auditors read; admin anchors
    cp = api.post("/audit/checkpoint", "adm1").json()
    assert cp["simulated_anchor"] is True
    v1 = api.get("/audit/verify", "adm1").json()
    assert (
        v1["chain_ok"]
        and v1["checkpoint"]["checkpoints"] == 1
        and not v1["checkpoint"]["truncation_detected"]
    )


def test_tamper_is_detected_by_verify(api, state):
    api.post("/applications", "ops1", json=APP)
    api.post("/audit/checkpoint", "adm1")
    db = state.svc.repos.db
    db.conn.execute("DROP TRIGGER audit_no_update")  # simulates an attacker with raw DB access
    db.conn.execute(
        "UPDATE audit_events SET payload = replace(payload, 'system', 'mallory') WHERE sequence = 1"
    )
    v = api.get("/audit/verify", "aud1").json()
    assert v["chain_ok"] is False and v["problems"]


def test_checkpoint_not_configured(api, state):
    state.config.checkpoint_dir = None
    assert api.post("/audit/checkpoint", "adm1").status_code == 409
    assert api.get("/audit/verify", "aud1").json()["checkpoint"] == {"configured": False}


def test_user_management(api, state):
    ok = api.post("/users", "adm1", json={"username": "newuser", "display_name": "New User",
                                          "role": "auditor", "password": PW})  # fmt: skip
    assert ok.status_code == 201 and ok.json()["role"] == "auditor"
    assert "password" not in ok.text and "hash" not in ok.text
    dup = api.post(
        "/users",
        "adm1",
        json={"username": "newuser", "display_name": "X", "role": "auditor", "password": PW},
    )
    assert dup.status_code == 422
    for bad in ({"role": "superuser"}, {"username": "a b"}, {"password": "short"}):
        body = {"username": "other1", "display_name": "O", "role": "auditor", "password": PW, **bad}
        assert api.post("/users", "adm1", json=body).status_code == 422
    assert api.post("/users", "ops1", json={"username": "zz9", "display_name": "Z", "role": "administrator",
                                            "password": PW}).status_code == 403  # fmt: skip
    me = api.get("/auth/me", "uw1").json()
    assert me["role_label"] == "Credit Underwriter" and "decide:approve" in me["capabilities"]
    adm = api.get("/auth/me", "adm1").json()
    assert not any(c.startswith("decide:") for c in adm["capabilities"])
    users = api.get("/users", "adm1").json()
    assert len(users) >= 7


def test_unexpected_errors_are_sanitised(api, state, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("secret internal detail /etc/db")

    monkeypatch.setattr(state.reporting, "status_counts", boom)
    from fastapi.testclient import TestClient

    from loanflow.api.app import create_app

    with TestClient(create_app(state.config, state), raise_server_exceptions=False) as c:
        tok = c.post("/api/v1/auth/login", json={"username": "ops1", "password": PW}).json()[
            "access_token"
        ]
        r = c.get("/api/v1/dashboard/metrics", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 500 and r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secret" not in r.text and r.json()["error"]["correlation_id"]
