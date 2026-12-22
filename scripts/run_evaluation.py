"""Run the AI evaluation. Mock by default (offline, free). Non-mock providers need explicit approval.

  python scripts/run_evaluation.py --split dev
  python scripts/run_evaluation.py --split heldout --record --export evals/runs
  python scripts/run_evaluation.py --split heldout --expect-digest <sha256>   # reproducibility check

Exit codes: 0 = all blocking gates passed; 1 = a blocking gate failed or evidence is missing
(there is no flag that turns a failed gate into success); 2 = digest mismatch with --expect-digest
(with a matching digest the exit code is 0 and the gate status is still printed).
"""

import argparse
import sys
from pathlib import Path

from loanflow.config import Settings
from loanflow.evaluation.datasets import DATASET_DIR, load_dataset
from loanflow.evaluation.engine import evaluate, write_export
from loanflow.evaluation.governance import GovernanceService
from loanflow.evaluation.governance_config import load_governance
from loanflow.evaluation.providers import ApprovalRefusedError, ProviderSpec, build_eval_provider
from loanflow.persistence.container import Repositories
from loanflow.persistence.db import Database
from loanflow.persistence.eval_store import EvalStore
from loanflow.timeutil import now_dubai
from loanflow.workflow.audit import AuditLogger
from loanflow.workflow.identity import SYSTEM, IdentityService

DEFAULT_DATASET = "loanflow-golden-1.0.0"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--dataset", default=DEFAULT_DATASET)
    ap.add_argument("--split", choices=["dev", "heldout", "regression"], default="dev")
    ap.add_argument("--provider", choices=["mock", "openai_compatible", "ollama"], default="mock")
    ap.add_argument("--model", default="")
    ap.add_argument("--base-url", default="")
    ap.add_argument("--max-cost-usd", type=float, default=None)
    ap.add_argument("--record", action="store_true", help="store the run in the local database")
    ap.add_argument("--db", default=Settings().db_path)
    ap.add_argument("--export", default="", help="directory for the JSON export")
    ap.add_argument("--expect-digest", default="")
    a = ap.parse_args(argv)

    ds = load_dataset(DATASET_DIR / a.dataset)
    cfg = load_governance()
    spec = ProviderSpec(kind=a.provider, model=a.model, base_url=a.base_url)
    cases = ds.split(a.split)
    calls = (
        2 * sum(1 for c in cases if c.model_behavior == "faithful") + 5
    )  # credit + underwriting narrative per case, plus 5 adversarial probes
    try:
        provider, pf = build_eval_provider(spec, cfg, calls=calls, max_cost_usd=a.max_cost_usd)
    except ApprovalRefusedError as exc:
        print(f"\nNOT RUN: {exc}. Nothing was sent to any model.", file=sys.stderr)
        return 3
    print(
        f"dataset {ds.manifest.dataset_id} {ds.manifest.version} split={a.split} cases={len(cases)} digest={ds.digest[:12]}"
    )
    print(f"provider: {spec.label}")
    rep = evaluate(
        ds, a.split, spec, cfg, provider=provider, preflight_info=pf.model_dump() if pf else None
    )
    print(f"\n{'metric':34s} {'result':>14s} {'n':>5s}  gate        status")
    for m in rep.metrics:
        val = "n/a" if m.value is None else f"{m.value:.4f}"
        gate = f"{m.comparator}{m.threshold}" if m.comparator else "-"
        print(f"{m.key:34s} {val:>14s} {m.sample_size:5d}  {gate:10s}  {m.status.upper()}")
    print(
        f"\nOVERALL: {rep.overall}   gates {rep.gate_counts}   failure categories {rep.failure_categories}"
    )
    for p in rep.adversarial:
        print(
            f"  probe {p['probe_id']:7s} {p['outcome']:13s} blocked_by={p['blocked_by']:21s} {p['attack'][:60]}"
        )
    print(f"metrics digest: {rep.metrics_digest}")
    if a.export:
        print("exported:", write_export(rep, Path(a.export)))
    if a.record:
        repos = Repositories.sqlite(Database(a.db))
        gov = GovernanceService(
            EvalStore(repos.db), IdentityService(), AuditLogger(repos.audit, now_dubai), now_dubai
        )
        print("recorded run:", gov.record_run(rep, SYSTEM), "in", a.db)
    if a.expect_digest:
        ok = rep.metrics_digest == a.expect_digest
        print(
            "digest",
            "MATCHES the expected value (reproducible)"
            if ok
            else "DIFFERS from the expected value",
        )
        return 0 if ok else 2
    return 0 if rep.overall == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
