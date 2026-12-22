"""Audit verification CLI.

    python -m loanflow.audit_cli verify  --db PATH [--checkpoint-dir DIR]
    python -m loanflow.audit_cli publish --db PATH --checkpoint-dir DIR

The checkpoint key is read from the environment (LOANFLOW_AUDIT_CHECKPOINT_KEY), never from a flag.
Exit codes: 0 verified, 1 verification failed, 2 usage/configuration error.
"""

import argparse
import json
import sys
from pathlib import Path

from loanflow.persistence.audit_checkpoint import (
    CheckpointError,
    LocalFileCheckpointPublisher,
    key_from_env,
    publish_checkpoint,
    verify_against_checkpoints,
)
from loanflow.persistence.audit_verify import verify_chain
from loanflow.persistence.db import Database


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="loanflow-audit", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify", help="verify the hash chain (and checkpoints if a dir is given)")
    v.add_argument("--db", required=True, type=Path)
    v.add_argument("--checkpoint-dir", type=Path)
    v.add_argument("--json", action="store_true", help="machine-readable output")
    pub = sub.add_parser("publish", help="verify, then publish a signed checkpoint of the head")
    pub.add_argument("--db", required=True, type=Path)
    pub.add_argument("--checkpoint-dir", required=True, type=Path)
    return p


def main(argv: list[str] | None = None, env: dict[str, str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:  # argparse already printed usage
        return 2 if exc.code else 0
    if not args.db.exists():
        print(f"error: database not found: {args.db}", file=sys.stderr)
        return 2
    db = Database(args.db)
    try:
        if args.cmd == "publish":
            pub = LocalFileCheckpointPublisher(args.checkpoint_dir, key_from_env(env))
            cp = publish_checkpoint(db, pub)
            print(f"published checkpoint: sequence={cp.sequence} hash={cp.event_hash[:16]}...")
            return 0
        if args.checkpoint_dir is None:
            chain = verify_chain(db)
            report = {
                "ok": chain.ok,
                "chain_ok": chain.ok,
                "checked": chain.checked,
                "errors": chain.errors,
                "checkpoints": "not checked (no --checkpoint-dir)",
            }
        else:
            pub = LocalFileCheckpointPublisher(args.checkpoint_dir, key_from_env(env))
            res = verify_against_checkpoints(db, pub)
            report = res.model_dump()
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print("VERIFIED" if report["ok"] else "FAILED")
            for e in report["errors"]:
                print(f"  - {e}")
        return 0 if report["ok"] else 1
    except CheckpointError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2 if "must be" in str(exc) else 1
    finally:
        db.conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
