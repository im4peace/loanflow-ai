import io
from datetime import timedelta

from loanflow.documents.pdf import make_pdf
from tests.api.conftest import PW

APP = {"product_id": "PL-STD", "requested_amount": "100000.00", "tenor_months": 24,
       "scenario": "eligible"}  # fmt: skip


def _ready(api, user="ops1"):
    aid = api.post("/applications", user, json=APP).json()["application"]["application_id"]
    api.post(f"/applications/{aid}/workflow/run", user)
    rec = api.get(f"/applications/{aid}/recommendations", "uw1").json()[0]["recommendation"]
    body = {"recommendation_id": rec["recommendation_id"], "recommendation_version": rec["version"],
            "application_fingerprint": rec["application_fingerprint"], "outcome": "approved",
            "reason": "reviewed in full"}  # fmt: skip
    return aid, body


# ---------------------------------------------------------------- authentication
def test_unauthenticated_requests_are_refused(api):
    for path in ("/applications", "/dashboard/metrics", "/audit/events", "/agents/executions"):
        r = api.get(path, None)
        assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHENTICATED"
    assert api.get("/health", None).status_code == 200  # the only open endpoint


def test_login_failure_is_generic_and_audited(api, state):
    a = api.login("ops1", "wrong-password-xx")
    b = api.login("nobody", "wrong-password-xx")
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["message"] == b.json()["error"]["message"]  # no user enumeration
    events = [e for e in state.svc.repos.audit.list() if e.event_type.value == "login_failed"]
    assert len(events) == 2
    assert "ops1" not in str([e.details for e in events])  # hashed subject, never raw input


def test_login_rate_limit_then_correct_password_still_blocked(api):
    for _ in range(5):
        assert api.login("ops2", "bad-password-123").status_code == 401
    r = api.login("ops2", PW)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0


def test_forged_and_malformed_tokens_rejected(api):
    for tok in ("lf_" + "A" * 43, "garbage", "Bearer", "lf_" + "x" * 500):
        r = api.c.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 401


def test_token_replay_after_logout_rejected(api):
    h = api.h("ops1")
    assert api.c.get("/api/v1/auth/me", headers=h).status_code == 200
    assert api.c.post("/api/v1/auth/logout", headers=h).status_code == 204
    assert api.c.get("/api/v1/auth/me", headers=h).status_code == 401


def test_expired_session_rejected(api, state):
    h = api.h("ops1")
    real = state.auth.clock
    state.auth.clock = lambda: real() + timedelta(seconds=state.auth.session_ttl + 5)
    try:
        assert api.c.get("/api/v1/auth/me", headers=h).status_code == 401
    finally:
        state.auth.clock = real


def test_deactivated_user_loses_session_immediately(api, state):
    h = api.h("ops2")
    uid = next(u.user_id for u in state.auth.list_users() if u.username == "ops2")
    from loanflow.workflow.identity import SYSTEM

    state.auth.set_active(uid, False, SYSTEM)
    assert api.c.get("/api/v1/auth/me", headers=h).status_code == 401
    assert api.login("ops2").status_code == 401


def test_tokens_and_hashes_never_stored_in_clear(state, api):
    tok = api.h("ops1")["Authorization"].split()[1]
    rows = state.svc.repos.db.conn.execute("SELECT token_hash FROM sessions").fetchall()
    assert all(tok != r["token_hash"] for r in rows)
    pw = state.svc.repos.db.conn.execute("SELECT password_hash FROM users").fetchone()[0]
    assert pw.startswith("$argon2id$") and PW not in pw


# ---------------------------------------------------------------- authorisation
def test_role_violations(api):
    assert (
        api.post("/applications", "uw1", json=APP).status_code == 403
    )  # underwriter cannot intake
    assert api.post("/applications", "aud1", json=APP).status_code == 403
    assert api.get("/audit/events", "ops1").status_code == 403
    assert api.get("/users", "uw1").status_code == 403
    assert api.get("/users", "adm1").status_code == 200
    assert (
        api.post("/integrations/bureau/scenario", "uw1", json={"scenario": "standard"}).status_code
        == 403
    )


def test_administrator_cannot_decide(api):
    aid, body = _ready(api)
    r = api.post(f"/applications/{aid}/decisions", "adm1", json=body)
    assert r.status_code == 403
    assert api.post(f"/applications/{aid}/decisions", "ops1", json=body).status_code == 403
    assert api.post(f"/applications/{aid}/decisions", "aud1", json=body).status_code == 403
    assert api.get(f"/applications/{aid}", "ops1").json()["status"] == "pending_human_review"


def test_risk_reviewer_cannot_approve_but_can_decline(api):
    aid, body = _ready(api)
    assert api.post(f"/applications/{aid}/decisions", "risk1", json=body).status_code == 403
    body["outcome"] = "declined"
    r = api.post(f"/applications/{aid}/decisions", "risk1", json=body)
    assert r.status_code == 201 and r.json()["resulting_status"] == "rejected"


def test_decider_identity_comes_from_session_not_body(api):
    aid, body = _ready(api)
    r = api.post(
        f"/applications/{aid}/decisions", "uw1", json={**body, "decided_by": "Someone Else"}
    )
    assert r.status_code == 422  # unknown field refused (extra=forbid)
    r = api.post(f"/applications/{aid}/decisions", "uw1", json=body)
    assert r.status_code == 201 and r.json()["decided_by"] == "Uw1"


def test_decision_requires_reason_and_is_single_use(api):
    aid, body = _ready(api)
    assert (
        api.post(f"/applications/{aid}/decisions", "uw1", json={**body, "reason": "ok"}).status_code
        == 422
    )
    assert api.post(f"/applications/{aid}/decisions", "uw1", json=body).status_code == 201
    again = api.post(f"/applications/{aid}/decisions", "uw1", json=body)
    assert again.status_code == 409


def test_stale_recommendation_rejected(api):
    aid, body = _ready(api)
    r = api.post(
        f"/applications/{aid}/decisions", "uw1", json={**body, "recommendation_version": 99}
    )
    assert r.status_code == 409
    r = api.post(
        f"/applications/{aid}/decisions", "uw1", json={**body, "application_fingerprint": "0" * 64}
    )
    assert r.status_code == 409
    assert api.get(f"/applications/{aid}", "uw1").json()["status"] == "pending_human_review"


def test_decision_refused_when_not_pending_review(api):
    aid = api.post("/applications", "ops1", json=APP).json()["application"]["application_id"]
    r = api.post(f"/applications/{aid}/decisions", "uw1", json={
        "recommendation_id": "00000000-0000-0000-0000-000000000001", "recommendation_version": 1,
        "application_fingerprint": "a" * 64, "outcome": "approved", "reason": "not ready yet"})  # fmt: skip
    assert r.status_code in (404, 409)
    assert api.get(f"/applications/{aid}", "uw1").json()["status"] == "submitted"


def test_cross_application_access_denied(api, state):
    aid = api.post("/applications", "ops1", json=APP).json()["application"]["application_id"]
    for path in ("", "/timeline", "/workflow", "/assessment", "/documents", "/decisions"):
        assert api.get(f"/applications/{aid}{path}", "ops2").status_code == 404
    assert api.post(f"/applications/{aid}/workflow/run", "ops2").status_code == 404
    assert api.get("/applications", "ops2").json()["total"] == 0
    assert api.get("/applications", "ops1").json()["total"] == 1
    assert api.get("/applications", "uw1").json()["total"] == 1
    assert api.get("/dashboard/metrics", "ops2").json()["kpis"]["total"] == 0
    denied = [e for e in state.svc.repos.audit.list() if e.event_type.value == "access_denied"]
    assert denied  # the attempt is on the record


def test_invalid_state_transition_through_api(api):
    aid = api.post("/applications", "ops1", json=APP).json()["application"]["application_id"]
    api.post(f"/applications/{aid}/workflow/run", "ops1")
    assert api.post(f"/applications/{aid}/workflow/run", "ops1").status_code in (200, 409)
    aid2, body = _ready(api)
    api.post(f"/applications/{aid2}/decisions", "uw1", json=body)
    r = api.post(f"/applications/{aid2}/workflow/run", "ops1")
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_WORKFLOW_STATE"


# ---------------------------------------------------------------- idempotency / validation
def test_idempotency_key_replay_and_conflict(api):
    h = {"Idempotency-Key": "abcdef123456"}
    first = api.post("/applications", "ops1", json={**APP, "scenario": None, "synthetic_documents": True,
        "applicant": {"full_name": "Test Person", "date_of_birth": "1990-01-01", "nationality": "Emirati",
                      "gross_monthly_income": "20000.00", "employer_name": "Acme LLC"}}, headers=h)  # fmt: skip
    assert first.status_code == 201, first.text
    again = api.post("/applications", "ops1", json={**APP, "scenario": None, "synthetic_documents": True,
        "applicant": {"full_name": "Test Person", "date_of_birth": "1990-01-01", "nationality": "Emirati",
                      "gross_monthly_income": "20000.00", "employer_name": "Acme LLC"}}, headers=h)  # fmt: skip
    assert again.headers["Idempotent-Replay"] == "true"
    assert again.json() == first.json()
    other = api.post(
        "/applications", "ops1", json={**APP, "requested_amount": "50000.00"}, headers=h
    )
    assert other.status_code == 422 and other.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert api.get("/applications", "ops1").json()["total"] == 1


def test_validation_errors_use_the_common_error_model(api):
    r = api.post("/applications", "ops1", json={"product_id": "PL-STD", "requested_amount": "-5",
                                                "tenor_months": 0, "scenario": "eligible"})  # fmt: skip
    body = r.json()["error"]
    assert r.status_code == 422 and body["code"] == "VALIDATION_ERROR" and body["details"]
    assert (
        len(body["correlation_id"]) >= 8 and r.headers["X-Correlation-ID"] == body["correlation_id"]
    )
    r = api.c.get("/api/v1/health", headers={"X-Correlation-ID": "trace-12345678"})
    assert r.headers["X-Correlation-ID"] == "trace-12345678"
    r = api.c.get("/api/v1/health", headers={"X-Correlation-ID": "bad id with spaces!!"})
    assert r.headers["X-Correlation-ID"] != "bad id with spaces!!"


def test_pagination_and_filters(api):
    for _ in range(3):
        api.post("/applications", "ops1", json={**APP, "scenario": "eligible"})
    r = api.get("/applications", "uw1", params={"page_size": 2, "page": 2}).json()
    assert r["total"] == 3 and len(r["items"]) == 1
    assert api.get("/applications", "uw1", params={"page_size": 500}).status_code == 422
    assert api.get("/applications", "uw1", params={"status": "bogus"}).status_code == 422
    assert api.get("/applications", "uw1", params={"status": "submitted"}).json()["total"] == 3
    assert api.get("/applications", "uw1", params={"q": "Demo Applicant"}).json()["total"] == 3
    assert api.get("/applications", "uw1", params={"q": "' OR 1=1 --"}).json()["total"] == 0
    assert api.get("/applications", "uw1", params={"date_from": "2999-01-01"}).json()["total"] == 0


def test_unknown_routes_and_internal_errors_do_not_leak(api):
    r = api.get("/nope", "ops1")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
    assert api.get("/applications/not-a-uuid", "uw1").status_code == 422


# ---------------------------------------------------------------- document upload security
def _upload(api, aid, name, data, ctype="application/pdf", user="ops1"):
    return api.post(
        f"/applications/{aid}/documents", user, files={"file": (name, io.BytesIO(data), ctype)}
    )


def test_document_upload_security(api, state):
    aid = api.post("/applications", "ops1", json={**APP, "scenario": None, "applicant_id": None,
        "applicant": {"full_name": "Upload Tester", "date_of_birth": "1990-01-01", "nationality": "Emirati",
                      "gross_monthly_income": "20000.00"}}).json()["application"]["application_id"]  # fmt: skip
    good = make_pdf(["SALARY CERTIFICATE (SYNTHETIC)", "Employee Name: Upload Tester"])
    assert _upload(api, aid, "salary.pdf", good).status_code == 201
    assert _upload(api, aid, "salary.pdf", good).status_code == 409  # identical content refused
    assert _upload(api, aid, "../../etc/passwd.pdf", make_pdf(["x"])).status_code in (201, 400)
    names = [d["safe_name"] for d in api.get(f"/applications/{aid}/documents", "ops1").json()]
    assert not any("/" in n or ".." in n for n in names)  # path components never survive
    assert _upload(api, aid, "evil.exe", b"MZ\x90\x00").status_code in (400, 415)
    assert _upload(api, aid, "fake.pdf", b"not really a pdf").status_code in (400, 415)
    big = b"%PDF-1.4\n" + b"0" * (state.config.max_upload_bytes + 10)
    assert _upload(api, aid, "big.pdf", big).status_code == 413
    assert _upload(api, aid, "x.pdf", good, user="uw1").status_code == 403
    assert _upload(api, aid, "y.pdf", make_pdf(["y"]), user="ops2").status_code == 404
