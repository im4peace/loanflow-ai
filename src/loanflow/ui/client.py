"""The UI's only door to the system: a thin typed wrapper over the REST API.

No database, service or domain import is allowed in ``loanflow.ui`` (AST-enforced). The HTTP session
is injectable so tests can route calls into an in-process API without opening a socket."""

import os
from typing import Any

DEFAULT_URL = "http://127.0.0.1:8000/api/v1"


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, correlation_id: str = "", details=None
    ):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.correlation_id, self.details = correlation_id, details or []

    def __str__(self) -> str:
        ref = f" (ref {self.correlation_id})" if self.correlation_id else ""
        return f"{self.message}{ref}"


class SessionExpiredError(ApiError):
    pass


class UnreachableError(ApiError):
    pass


def default_session():
    import requests

    return requests.Session()


class ApiClient:
    def __init__(self, base_url: str | None = None, session: Any = None, token: str | None = None):
        self.base = (base_url or os.environ.get("LOANFLOW_API_URL") or DEFAULT_URL).rstrip("/")
        self.session = session or default_session()
        self.token = token

    # ------------------------------------------------------------ transport
    def _call(self, method: str, path: str, **kw) -> Any:
        headers = dict(kw.pop("headers", {}))
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            if hasattr(self.session, "adapters"):  # a real requests.Session
                kw["timeout"] = 60
            r = self.session.request(method, self.base + path, headers=headers, **kw)
        except Exception as exc:  # connection refused, DNS, timeout
            raise UnreachableError(0, "UNREACHABLE", f"API not reachable at {self.base}") from exc
        if r.status_code == 204:
            return None
        ctype = r.headers.get("content-type", "")
        data = r.json() if "json" in ctype else r.text
        if r.status_code >= 400:
            err = data.get("error", {}) if isinstance(data, dict) else {}
            cls = SessionExpiredError if r.status_code == 401 and self.token else ApiError
            raise cls(r.status_code, err.get("code", "HTTP_ERROR"), err.get("message", str(data)[:200]),
                      err.get("correlation_id", ""), err.get("details"))  # fmt: skip
        return data

    def get(self, path: str, **params) -> Any:
        return self._call(
            "GET", path, params={k: v for k, v in params.items() if v not in (None, "")}
        )

    def post(self, path: str, body: dict | None = None, **kw) -> Any:
        return self._call("POST", path, json=body, **kw)

    # ------------------------------------------------------------ auth
    def login(self, username: str, password: str) -> dict:
        self.token = None
        out = self._call("POST", "/auth/login", json={"username": username, "password": password})
        self.token = out["access_token"]
        return out

    def logout(self) -> None:
        try:
            if self.token:
                self._call("POST", "/auth/logout")
        finally:
            self.token = None

    def me(self) -> dict:
        return self.get("/auth/me")

    # ------------------------------------------------------------ resources
    def health(self) -> dict:
        return self.get("/health")

    def metrics(self) -> dict:
        return self.get("/dashboard/metrics")

    def products(self) -> list[dict]:
        return self.get("/products")

    def applicants(self, q: str = "") -> list[dict]:
        return self.get("/applicants", q=q)

    def calculate(self, product_id: str, amount: str, tenor: int, rate: str | None = None) -> dict:
        body = {"product_id": product_id, "requested_amount": amount, "tenor_months": tenor}
        if rate:
            body["annual_rate_pct"] = rate
        return self.post("/calculator", body)

    def create_application(self, body: dict, idempotency_key: str) -> dict:
        return self._call(
            "POST", "/applications", json=body, headers={"Idempotency-Key": idempotency_key}
        )

    def applications(self, **filters) -> dict:
        return self.get("/applications", **filters)

    def application(self, aid: str) -> dict:
        return self.get(f"/applications/{aid}")

    def timeline(self, aid: str) -> list[dict]:
        return self.get(f"/applications/{aid}/timeline")

    def documents(self, aid: str) -> list[dict]:
        return self.get(f"/applications/{aid}/documents")

    def upload_document(self, aid: str, filename: str, data: bytes) -> dict:
        return self._call("POST", f"/applications/{aid}/documents",
                          files={"file": (filename, data, "application/pdf")})  # fmt: skip

    def synthetic_documents(self, aid: str) -> list[dict]:
        return self.post(f"/applications/{aid}/documents/synthetic")

    def workflow(self, aid: str) -> dict:
        return self.get(f"/applications/{aid}/workflow")

    def run_workflow(self, aid: str) -> dict:
        return self.post(f"/applications/{aid}/workflow/run")

    def assessment(self, aid: str) -> dict:
        return self.get(f"/applications/{aid}/assessment")

    def recommendations(self, aid: str) -> list[dict]:
        return self.get(f"/applications/{aid}/recommendations")

    def decisions(self, aid: str) -> list[dict]:
        return self.get(f"/applications/{aid}/decisions")

    def decide(self, aid: str, body: dict) -> dict:
        return self.post(f"/applications/{aid}/decisions", body)

    def executions(self, **filters) -> dict:
        return self.get("/agents/executions", **filters)

    def integration_status(self) -> dict:
        return self.get("/integrations/status")

    def integration_calls(self, **filters) -> dict:
        return self.get("/integrations/calls", **filters)

    def set_scenario(self, adapter: str, scenario: str) -> dict:
        return self.post(f"/integrations/{adapter}/scenario", {"scenario": scenario})

    def audit_events(self, **filters) -> dict:
        return self.get("/audit/events", **filters)

    def audit_verify(self) -> dict:
        return self.get("/audit/verify")

    def audit_checkpoint(self) -> dict:
        return self.post("/audit/checkpoint")

    def audit_export(self, **filters) -> str:
        return self.get("/audit/export", **filters)

    def users(self) -> list[dict]:
        return self.get("/users")

    def demo_scenarios(self) -> dict:
        return self.get("/demo/scenarios")
