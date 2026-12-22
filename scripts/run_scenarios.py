"""Run the ten reproducible SYNTHETIC scenarios offline and print outcomes with execution traces.

    python scripts/run_scenarios.py [--json] [--trace]

Exit code 1 if any scenario does not reach its expected status AND recorded reason.
Everything is simulated: mock LLM, simulated integrations, generated PDFs, in-memory SQLite.
"""

import argparse
import json
import sys
from dataclasses import asdict

from loanflow.scenarios import run_all


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--trace", action="store_true", help="print per-step traces")
    args = ap.parse_args()
    reports = run_all()
    if args.json:
        print(json.dumps([asdict(r) for r in reports], indent=2))
    else:
        print("LoanFlow AI - synthetic scenarios (SIMULATED integrations, synthetic data only)\n")
        for r in reports:
            print(f"{r.number:>2}. {r.name}")
            print(f"    expected={r.expected}  observed={r.status}  {'PASS' if r.ok else 'FAIL'}")
            for n in r.notes:
                print(f"    {n}")
            if args.trace:
                for label, rows in (("steps", r.steps), ("integration calls", r.integration_calls),
                                    ("agent executions", r.executions)):  # fmt: skip
                    for row in rows:
                        print(f"      [{label}] {row}")
                print(f"      [audit] events={r.audit_events} chain_ok={r.audit_chain_ok} "
                      f"human_decisions={r.approvals_recorded}")  # fmt: skip
        passed = sum(r.ok for r in reports)
        print(f"\n{passed}/{len(reports)} scenarios matched their expected outcome and reason")
    return 0 if all(r.ok for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
