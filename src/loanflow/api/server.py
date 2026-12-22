"""Run the API with uvicorn. Binds to loopback only unless explicitly overridden."""

import argparse
import ipaddress
import os
import secrets
from pathlib import Path

from loanflow.api.state import ApiConfig

LOCAL_DIR = Path("data/local")


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def checkpoint_key(path: Path, override: str | None = None) -> bytes:
    """A per-install random key kept beside the DB (git-ignored). Same-host: a SIMULATED anchor."""
    env = override if override is not None else os.environ.get("LOANFLOW_AUDIT_CHECKPOINT_KEY")
    if env:
        return env.encode()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip().encode()


def config_from_env(env: dict[str, str] | None = None) -> ApiConfig:
    env = dict(os.environ if env is None else env)
    base = Path(env.get("LOANFLOW_LOCAL_DIR", str(LOCAL_DIR)))
    base.mkdir(parents=True, exist_ok=True)
    return ApiConfig(
        db_path=env.get("LOANFLOW_DB_PATH", str(base / "loanflow.db")),
        session_ttl_s=int(env.get("LOANFLOW_SESSION_TTL_S", "1800")),
        checkpoint_dir=str(base / "checkpoints"),
        checkpoint_key=checkpoint_key(
            base / "checkpoint.key", env.get("LOANFLOW_AUDIT_CHECKPOINT_KEY")
        ),
        demo_mode=env.get("LOANFLOW_DEMO_MODE", "1") != "0",
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="LoanFlow AI API (SIMULATED demo)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument(
        "--i-understand-this-is-not-hardened",
        action="store_true",
        help="allow a non-loopback bind (no isolation, TLS or abuse controls are provided)",
    )
    args = ap.parse_args(argv)
    if not is_loopback(args.host) and not args.i_understand_this_is_not_hardened:
        ap.error(
            f"refusing to bind {args.host!r}: this demo is localhost-only. Do not expose a "
            "writable demo instance without isolation, authentication hardening and abuse controls."
        )
    import uvicorn

    from loanflow.api.app import create_app

    app = create_app(config_from_env())
    uvicorn.run(app, host=args.host, port=args.port, log_level="info", server_header=False)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
