"""Hash-chain verification for the audit log (independent of the append path)."""

from pydantic import BaseModel

from loanflow.domain.models import GENESIS_HASH, AuditEvent
from loanflow.persistence.db import Database


class ChainVerification(BaseModel):
    ok: bool
    checked: int
    head_sequence: int | None
    head_hash: str | None
    errors: list[str]


def verify_chain(
    db: Database, expected_head: tuple[int, str] | None = None, start_sequence: int = 1
) -> ChainVerification:
    """Re-derive every hash and link from stored rows.

    ``start_sequence`` > 1 verifies only the segment from that event onward (anchored on the stored
    hash of the preceding row).

    Detects: edited payloads, deleted/inserted rows (sequence gaps), reordering, duplicate
    event ids, column/payload disagreement. ``expected_head`` is an externally held checkpoint
    (sequence, hash); without it, truncation of the log's tail is NOT detectable.
    """
    errors: list[str] = []
    prev_hash, expected_seq, seen_ids = GENESIS_HASH, start_sequence, set()
    if start_sequence > 1:
        # Segment mode: trust the stored hash of the row just before the segment as the anchor.
        # Cheaper than a full scan; a full verification is still just start_sequence=1.
        anchor = db.conn.execute(
            "SELECT event_hash FROM audit_events WHERE sequence = ?", (start_sequence - 1,)
        ).fetchone()
        if anchor is None:
            errors.append(f"anchor event {start_sequence - 1} missing")
        else:
            prev_hash = anchor["event_hash"]
    last: tuple[int, str] | None = None
    rows = db.conn.execute(
        "SELECT sequence, event_id, prev_hash, event_hash, payload "
        "FROM audit_events WHERE sequence >= ? ORDER BY sequence",
        (start_sequence,),
    ).fetchall()
    for row in rows:
        seq = row["sequence"]
        try:
            ev = AuditEvent.model_validate_json(row["payload"])
        except ValueError:
            errors.append(f"seq {seq}: payload unreadable")
            expected_seq = seq + 1
            continue
        if seq != expected_seq:
            errors.append(f"seq {seq}: expected {expected_seq} (gap or reorder)")
        if ev.sequence != seq:
            errors.append(f"seq {seq}: payload sequence {ev.sequence} disagrees with row")
        if row["prev_hash"] != prev_hash or ev.prev_hash != prev_hash:
            errors.append(f"seq {seq}: broken link to previous event")
        if not ev.verify() or row["event_hash"] != ev.event_hash:
            errors.append(f"seq {seq}: hash mismatch (content altered)")
        if str(ev.event_id) in seen_ids or str(ev.event_id) != row["event_id"]:
            errors.append(f"seq {seq}: duplicate or inconsistent event_id")
        seen_ids.add(row["event_id"])
        prev_hash, expected_seq, last = row["event_hash"], seq + 1, (seq, row["event_hash"])
    if expected_head is not None and last != expected_head:
        errors.append(f"head {last} does not match trusted checkpoint {expected_head}")
    return ChainVerification(
        ok=not errors,
        checked=len(rows),
        head_sequence=last[0] if last else None,
        head_hash=last[1] if last else None,
        errors=errors,
    )
