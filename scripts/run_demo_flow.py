"""End-to-end demo through the REAL HTTP API (a running server is required).

Signs in with the local demo accounts from data/local/demo_credentials.txt, runs scenarios, performs a
genuine human review as the underwriter account, and verifies the audit chain. Also serves as the API
smoke test. All data is synthetic."""

import argparse
import sys
import uuid
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8000/api/v1"
SCENARIOS = ["eligible", "incomplete-docs", "identity-mismatch", "compliance-match", "high-debt",
             "income-mismatch", "bureau-failure", "prompt-injection", "duplicate", "recovery"]  # fmt: skip


def creds(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            out[parts[0]] = parts[1]
    return out


class Flow:
    def __init__(self, base: str, cred: dict[str, str]) -> None:
        self.base, self.cred, self.tokens = base, cred, {}

    def h(self, user: str) -> dict:
        if user not in self.tokens:
            r = requests.post(
                f"{self.base}/auth/login",
                json={"username": user, "password": self.cred[user]},
                timeout=30,
            )
            r.raise_for_status()
            self.tokens[user] = r.json()["access_token"]
        return {"Authorization": f"Bearer {self.tokens[user]}"}

    def call(self, method: str, path: str, user: str, **kw):
        headers = {**self.h(user), **kw.pop("headers", {})}
        r = requests.request(method, self.base + path, headers=headers, timeout=120, **kw)
        if r.status_code >= 400:
            raise SystemExit(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
        return r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", default="all", help="'all' or a comma list of scenario keys")
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--credentials", default=str(ROOT / "data" / "local" / "demo_credentials.txt"))
    ap.add_argument(
        "--decide", default="eligible", help="scenario whose case gets a human decision ('' = none)"
    )
    args = ap.parse_args()
    keys = SCENARIOS if args.scenarios == "all" else args.scenarios.split(",")
    f = Flow(args.base, creds(Path(args.credentials)))
    ops, uw, aud = "ops.demo", "underwriter.demo", "auditor.demo"
    print("LoanFlow AI demo flow (SIMULATED, synthetic data)\n")
    for key in keys:
        body = {
            "product_id": "PL-STD",
            "requested_amount": "100000.00",
            "tenor_months": 24,
            "scenario": key,
        }
        created = f.call(
            "POST", "/applications", ops, json=body, headers={"Idempotency-Key": uuid.uuid4().hex}
        ).json()
        aid = created["application"]["application_id"]
        wf = f.call("POST", f"/applications/{aid}/workflow/run", ops).json()
        status = wf["status"]
        if key == "bureau-failure" and status == "failed":
            print(f"  {key:<18} first run -> failed (safe failure)")
            f.call(
                "POST", "/integrations/bureau/scenario", "admin.demo", json={"scenario": "standard"}
            )
            status = f.call("POST", f"/applications/{aid}/workflow/run", ops).json()["status"]
        elif key == "recovery" and status != "pending_human_review":
            print(f"  {key:<18} interrupted before 'credit' -> resuming from checkpoint")
            status = f.call("POST", f"/applications/{aid}/workflow/run", ops).json()["status"]
        note = " (duplicate -> original returned)" if created["duplicate"] else ""
        print(f"  {key:<18} -> {status}{note}")
        if key == args.decide and status == "pending_human_review":
            rec = f.call("GET", f"/applications/{aid}/recommendations", uw).json()[0][
                "recommendation"
            ]
            d = f.call("POST", f"/applications/{aid}/decisions", uw, json={
                "recommendation_id": rec["recommendation_id"], "recommendation_version": rec["version"],
                "application_fingerprint": rec["application_fingerprint"], "outcome": "approved",
                "reason": "Demo review: policy checks passed and evidence reviewed."}).json()  # fmt: skip
            print(
                f"    human decision by {d['decided_by']}: {d['outcome']} -> {d['resulting_status']}"
            )
    v = f.call("GET", "/audit/verify", aud).json()
    print(f"\naudit chain intact: {v['chain_ok']} ({v['events_checked']} events)")
    m = f.call("GET", "/dashboard/metrics", aud).json()["kpis"]
    print("kpis:", m)
    return 0 if v["chain_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
