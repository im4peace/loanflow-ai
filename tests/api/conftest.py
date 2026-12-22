import pytest
from fastapi.testclient import TestClient

from loanflow.api.app import API_PREFIX, build_state, create_app
from loanflow.api.state import ApiConfig
from loanflow.evaluation.datasets import DATASET_DIR, Dataset, load_dataset
from loanflow.evaluation.engine import RunReport, evaluate
from loanflow.evaluation.governance_config import load_governance
from loanflow.evaluation.providers import ProviderSpec
from tests.unit._eval_support import with_guaranteed_failure

PW = "Correct-Horse-Battery-9"
USERS = {
    "ops1": "loan_operations",
    "ops2": "loan_operations",
    "uw1": "credit_underwriter",
    "risk1": "risk_reviewer",
    "aud1": "auditor",
    "adm1": "administrator",
}


@pytest.fixture(scope="session")
def heldout_report() -> RunReport:
    """A real mock evaluation (held-out split, four categories) for API/UI tests. Computed once."""
    ds = load_dataset(DATASET_DIR / "loanflow-golden-1.0.0")
    cats = {"valid_application", "prompt_injection", "unsupported_claims", "approval_impersonation"}
    small = with_guaranteed_failure(
        Dataset(manifest=ds.manifest, cases=[c for c in ds.cases if c.category in cats])
    )
    rep = evaluate(small, "heldout", ProviderSpec(), load_governance())
    assert (
        rep.overall == "FAIL"
    )  # a deliberately mislabelled case guarantees a failed gate for failure-path tests
    return rep


@pytest.fixture()
def state(tmp_path):
    cfg = ApiConfig(db_path=":memory:", checkpoint_dir=str(tmp_path / "cp"),
                    checkpoint_key=b"k" * 32)  # fmt: skip
    st = build_state(cfg)
    for name, role in USERS.items():
        st.auth.create_user(name, name.title(), role, PW)
    yield st
    st.svc.repos.db.close()


@pytest.fixture()
def client(state):
    with TestClient(create_app(state.config, state)) as c:
        yield c


class Api:
    def __init__(self, client: TestClient) -> None:
        self.c = client
        self.tokens: dict[str, str] = {}

    def login(self, user: str, password: str = PW):
        return self.c.post(
            f"{API_PREFIX}/auth/login", json={"username": user, "password": password}
        )

    def h(self, user: str) -> dict:
        if user not in self.tokens:
            r = self.login(user)
            assert r.status_code == 200, r.text
            self.tokens[user] = r.json()["access_token"]
        return {"Authorization": f"Bearer {self.tokens[user]}"}

    def req(self, method: str, path: str, user: str | None = None, **kw):
        headers = kw.pop("headers", {})
        if user:
            headers = {**self.h(user), **headers}
        return self.c.request(method, f"{API_PREFIX}{path}", headers=headers, **kw)

    def get(self, path, user, **kw):
        return self.req("GET", path, user, **kw)

    def post(self, path, user, **kw):
        return self.req("POST", path, user, **kw)


@pytest.fixture()
def api(client):
    return Api(client)
