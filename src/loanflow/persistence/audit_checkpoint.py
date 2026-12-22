"""Independent audit CHECKPOINTS: a simulated external anchor for the hash-chained audit log.

A checkpoint records (sequence, event_hash) of the audit head, authenticated with an HMAC key and
chained to the previous checkpoint. It is published to a store OUTSIDE the SQLite file, so deleting
the tail of the log, or rewriting the whole chain consistently, is detected at the next verify.

WHAT THIS IS NOT: a real independent trust boundary. ``LocalFileCheckpointPublisher`` writes to a
directory on the same machine. Anyone who can read the HMAC key and write both the database and
that directory (for example a hostile administrator) can forge a consistent history. A real
deployment would publish to an append-only/WORM store or a service operated by a different party,
with the key held in an HSM/KMS. See docs/AUDIT_AND_TRACEABILITY.md and docs/THREAT_MODEL.md.
"""

import hashlib
import hmac
import json
import os
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from loanflow.domain.errors import LoanFlowError
from loanflow.persistence.audit_verify import verify_chain
from loanflow.persistence.db import Database
from loanflow.timeutil import now_dubai

KEY_ENV = "LOANFLOW_AUDIT_CHECKPOINT_KEY"
MIN_KEY_BYTES = 16
CHECKPOINT_FILE = "audit-checkpoints.jsonl"
ROOT_MAC = "0" * 64


class CheckpointError(LoanFlowError):
    pass


class Checkpoint(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sequence: int
    event_hash: str
    published_at: str
    prev_mac: str  # mac of the previous checkpoint: chains the checkpoints themselves
    mac: str


class CheckpointVerification(BaseModel):
    ok: bool
    chain_ok: bool
    checkpoints_checked: int
    latest_checkpoint_sequence: int | None
    truncation_detected: bool
    errors: list[str]


def _mac(key: bytes, sequence: int, event_hash: str, published_at: str, prev_mac: str) -> str:
    msg = json.dumps([sequence, event_hash, published_at, prev_mac], separators=(",", ":"))
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


def key_from_env(env: dict[str, str] | None = None) -> bytes:
    raw = (env if env is not None else os.environ).get(KEY_ENV, "")
    if len(raw.encode()) < MIN_KEY_BYTES:
        raise CheckpointError(f"{KEY_ENV} must be set to at least {MIN_KEY_BYTES} bytes")
    return raw.encode()


class CheckpointPublisher(ABC):
    @abstractmethod
    def publish(self, sequence: int, event_hash: str, at: datetime) -> Checkpoint: ...

    @abstractmethod
    def read_all(self) -> list[Checkpoint]: ...

    @abstractmethod
    def verify_key(self, cp: Checkpoint) -> bool:
        """True if ``cp.mac`` is authentic for its fields."""


class LocalFileCheckpointPublisher(CheckpointPublisher):
    """SIMULATED external publisher: an append-only JSON-lines file in a separate directory."""

    def __init__(self, directory: str | Path, key: bytes) -> None:
        if len(key) < MIN_KEY_BYTES:
            raise CheckpointError(f"checkpoint key must be at least {MIN_KEY_BYTES} bytes")
        self.dir, self._key = Path(directory), key
        self.path = self.dir / CHECKPOINT_FILE

    def read_all(self) -> list[Checkpoint]:
        if not self.path.exists():
            return []
        out = []
        for n, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), start=1):
            try:
                out.append(Checkpoint.model_validate_json(line))
            except ValueError as exc:
                raise CheckpointError(f"checkpoint file line {n} is unreadable") from exc
        return out

    def verify_key(self, cp: Checkpoint) -> bool:
        good = _mac(self._key, cp.sequence, cp.event_hash, cp.published_at, cp.prev_mac)
        return hmac.compare_digest(good, cp.mac)

    def publish(self, sequence: int, event_hash: str, at: datetime) -> Checkpoint:
        existing = self.read_all()
        prev = existing[-1] if existing else None
        if prev and sequence <= prev.sequence:
            raise CheckpointError("checkpoint sequence must increase (log was not extended)")
        prev_mac = prev.mac if prev else ROOT_MAC
        stamp = at.isoformat()
        cp = Checkpoint(
            sequence=sequence, event_hash=event_hash, published_at=stamp, prev_mac=prev_mac,
            mac=_mac(self._key, sequence, event_hash, stamp, prev_mac),
        )  # fmt: skip
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(cp.model_dump_json() + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return cp


def publish_checkpoint(
    db: Database, publisher: CheckpointPublisher, clock: Callable[[], datetime] = now_dubai
) -> Checkpoint:
    """Verify the chain FIRST (never anchor a corrupt log), then publish its head."""
    v = verify_chain(db)
    if not v.ok:
        raise CheckpointError(
            "audit chain failed verification; refusing to publish: " + v.errors[0]
        )
    if v.head_sequence is None or v.head_hash is None:
        raise CheckpointError("audit log is empty; nothing to checkpoint")
    return publisher.publish(v.head_sequence, v.head_hash, clock())


def verify_against_checkpoints(
    db: Database, publisher: CheckpointPublisher
) -> CheckpointVerification:
    errors: list[str] = []
    chain = verify_chain(db)
    errors += [f"chain: {e}" for e in chain.errors]
    try:
        cps = publisher.read_all()
    except CheckpointError as exc:
        return CheckpointVerification(
            ok=False, chain_ok=chain.ok, checkpoints_checked=0, latest_checkpoint_sequence=None,
            truncation_detected=False, errors=[*errors, str(exc)],
        )  # fmt: skip
    truncated, prev_mac, prev_seq = False, ROOT_MAC, 0
    for cp in cps:
        if not publisher.verify_key(cp):
            errors.append(f"checkpoint @{cp.sequence}: authentication failed (forged or altered)")
        if cp.prev_mac != prev_mac:
            errors.append(f"checkpoint @{cp.sequence}: broken link (removed or reordered entry)")
        if cp.sequence <= prev_seq:
            errors.append(f"checkpoint @{cp.sequence}: sequence not increasing")
        prev_mac, prev_seq = cp.mac, cp.sequence
        row = db.conn.execute(
            "SELECT event_hash FROM audit_events WHERE sequence = ?", (cp.sequence,)
        ).fetchone()
        if row is None:
            truncated = True
            errors.append(f"TRUNCATION: audit log has no event {cp.sequence} (checkpointed head)")
        elif row["event_hash"] != cp.event_hash:
            errors.append(f"checkpoint @{cp.sequence}: event hash differs (history rewritten)")
    return CheckpointVerification(
        ok=not errors and chain.ok,
        chain_ok=chain.ok,
        checkpoints_checked=len(cps),
        latest_checkpoint_sequence=cps[-1].sequence if cps else None,
        truncation_detected=truncated,
        errors=errors,
    )
