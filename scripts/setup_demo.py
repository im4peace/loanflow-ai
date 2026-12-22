"""Create LOCAL-ONLY demo users with freshly generated random passwords.

Passwords are written to data/local/demo_credentials.txt (git-ignored, never committed) and are
printed nowhere else. Re-running keeps existing users; --reset recreates the database and passwords.
Do NOT reuse these accounts anywhere: they exist for a localhost demo of synthetic data only."""

import argparse
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from loanflow.api.app import build_state  # noqa: E402
from loanflow.api.server import config_from_env  # noqa: E402
from loanflow.auth.service import ROLE_LABELS, UserError  # noqa: E402

ACCOUNTS = [
    ("ops.demo", "loan_operations", "Demo Loan Operations"),
    ("underwriter.demo", "credit_underwriter", "Demo Credit Underwriter"),
    ("risk.demo", "risk_reviewer", "Demo Risk Reviewer"),
    ("auditor.demo", "auditor", "Demo Auditor"),
    ("admin.demo", "administrator", "Demo Administrator"),
]


def _record_mock_evaluations(state) -> None:
    """Record the COMMITTED, measured mock reports (evals/runs). Nothing is re-run or invented; each report's digest is verified."""
    from loanflow.evaluation.engine import RunReport
    from loanflow.evaluation.remediation import run_index
    from loanflow.workflow.identity import SYSTEM

    root = Path(__file__).resolve().parents[1]
    files = sorted(root.glob("evals/runs/*.json")) + sorted(
        root.glob("evals/runs/phase-5.1/*.json")
    )
    files = [f for f in files if f.name != "index.json"]
    reports = sorted(
        (RunReport.model_validate_json(f.read_text(encoding="utf-8")) for f in files),
        key=lambda r: r.created_at,
    )
    known = set(run_index())
    n = 0
    for rep in reports:
        if state.governance.store.get_run(rep.run_id):
            continue
        state.governance.record_run(rep, SYSTEM)
        n += 1
        print(
            f"Recorded committed mock report: dataset {rep.dataset['version']} split={rep.dataset['split']} overall={rep.overall} indexed={rep.run_id in known}"
        )
    if not n:
        print("Committed mock evaluation reports already recorded.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="delete the local demo database first")
    ap.add_argument(
        "--with-evaluation",
        action="store_true",
        help="record the committed, measured MOCK evaluation reports (digest-verified) so the Evaluation Center has data",
    )
    args = ap.parse_args()
    cfg = config_from_env()
    db = Path(cfg.db_path)
    cred_file = db.parent / "demo_credentials.txt"
    if args.reset:
        for p in (db, Path(str(db) + "-wal"), Path(str(db) + "-shm"), cred_file):
            p.unlink(missing_ok=True)
    state = build_state(cfg)
    lines, created = [], 0
    for username, role, display in ACCOUNTS:
        pw = secrets.token_urlsafe(15)
        try:
            state.auth.create_user(username, display, role, pw)
            lines.append(f"{username:<18} {pw:<24} {ROLE_LABELS[role]}")
            created += 1
        except UserError as exc:
            if "already exists" not in str(exc):
                raise
    if args.with_evaluation:
        _record_mock_evaluations(state)
    state.svc.repos.db.close()
    if created:
        header = "LOCAL DEMO CREDENTIALS - synthetic data only - never commit or reuse\n"
        body = header + "\n".join(lines) + "\n"
        if cred_file.exists():
            body = cred_file.read_text(encoding="utf-8") + "\n".join(lines) + "\n"
        cred_file.write_text(body, encoding="utf-8")
        print(f"Created {created} demo user(s). Credentials: {cred_file}")
    else:
        print(
            f"Demo users already exist. Credentials are in {cred_file} (use --reset to regenerate)."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
