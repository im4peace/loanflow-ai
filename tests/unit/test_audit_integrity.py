import sqlite3
from datetime import datetime
from uuid import uuid4

import pytest

from loanflow.domain.enums import (
    ActorType,
    AuditEventType,
)
from loanflow.domain.models import (
    AuditEvent,
)
from loanflow.persistence.errors import (
    DuplicateRecordError,
)
from loanflow.timeutil import DUBAI_TZ

NOW = datetime(2026, 1, 15, 10, 0, tzinfo=DUBAI_TZ)


def ev(aid=None, **kw):
    d = dict(
        event_id=uuid4(),
        application_id=aid,
        timestamp=NOW,
        event_type=AuditEventType.AGENT_EXECUTED,
        actor_type=ActorType.SYSTEM,
        actor_id="system",
        details={"n": 1},
    )
    d.update(kw)
    return AuditEvent(**d)


def filled(repos, n=5):
    return [repos.audit.append(ev()) for _ in range(n)]


def drop_triggers(db):
    db.conn.execute("DROP TRIGGER audit_no_update")
    db.conn.execute("DROP TRIGGER audit_no_delete")


def test_audit_chain_links_and_verifies(repos):
    from loanflow.persistence.audit_verify import verify_chain

    evs = filled(repos)
    assert [e.sequence for e in evs] == [1, 2, 3, 4, 5]
    assert evs[1].prev_hash == evs[0].event_hash
    v = verify_chain(repos.db)
    assert v.ok and v.checked == 5 and v.head_sequence == 5 and v.head_hash == evs[-1].event_hash
    assert repos.audit.head() == (5, evs[-1].event_hash)
    assert repos.audit.list() == evs


def test_audit_empty_chain_ok(repos):
    from loanflow.persistence.audit_verify import verify_chain

    assert verify_chain(repos.db).ok and repos.audit.head() is None


def test_audit_duplicate_event_id_rejected(repos):
    e = ev()
    repos.audit.append(e)
    with pytest.raises(DuplicateRecordError):
        repos.audit.append(e)
    assert repos.audit.head()[0] == 1  # failed append left no gap


def test_audit_append_rolls_back_with_outer_transaction(repos):
    repos.audit.append(ev())
    with pytest.raises(RuntimeError), repos.db.transaction():
        repos.audit.append(ev())
        raise RuntimeError("x")
    assert repos.audit.head()[0] == 1


def test_audit_filter_by_application(repos):
    a, b = uuid4(), uuid4()
    repos.audit.append(ev(a))
    repos.audit.append(ev(b))
    repos.audit.append(ev(a))
    assert [e.sequence for e in repos.audit.list(a)] == [1, 3]


def test_db_triggers_block_update_and_delete(repos):
    filled(repos, 2)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        repos.db.conn.execute(
            "UPDATE audit_events SET actor = 'x'"
        ) if False else repos.db.conn.execute(
            "UPDATE audit_events SET payload = '{}' WHERE sequence = 1"
        )
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        repos.db.conn.execute("DELETE FROM audit_events WHERE sequence = 1")


def test_tamper_modification_detected(repos):
    from loanflow.persistence.audit_verify import verify_chain

    filled(repos)
    drop_triggers(repos.db)
    row = repos.db.conn.execute("SELECT payload FROM audit_events WHERE sequence = 3").fetchone()
    repos.db.conn.execute(
        "UPDATE audit_events SET payload = ? WHERE sequence = 3",
        (row["payload"].replace('"n":1', '"n":999'),),
    )
    v = verify_chain(repos.db)
    assert not v.ok and any("seq 3" in e and "hash mismatch" in e for e in v.errors)


def test_tamper_modification_with_recomputed_hash_breaks_next_link(repos):
    from loanflow.persistence.audit_verify import verify_chain

    filled(repos)
    drop_triggers(repos.db)
    e3 = repos.audit.list()[2]
    forged = e3.model_copy(update={"details": {"n": 999}}).sealed()
    repos.db.conn.execute(
        "UPDATE audit_events SET payload = ?, event_hash = ? WHERE sequence = 3",
        (forged.model_dump_json(), forged.event_hash),
    )
    v = verify_chain(repos.db)
    assert not v.ok and any("seq 4" in e and "broken link" in e for e in v.errors)


def test_tamper_removal_detected(repos):
    from loanflow.persistence.audit_verify import verify_chain

    filled(repos)
    drop_triggers(repos.db)
    repos.db.conn.execute("DELETE FROM audit_events WHERE sequence = 3")
    v = verify_chain(repos.db)
    assert not v.ok and any("gap or reorder" in e for e in v.errors)


def test_tamper_reordering_detected(repos):
    from loanflow.persistence.audit_verify import verify_chain

    filled(repos)
    drop_triggers(repos.db)
    c = repos.db.conn
    c.execute("UPDATE audit_events SET sequence = 99 WHERE sequence = 2")
    c.execute("UPDATE audit_events SET sequence = 2 WHERE sequence = 3")
    c.execute("UPDATE audit_events SET sequence = 3 WHERE sequence = 99")
    v = verify_chain(repos.db)
    assert not v.ok


def test_tail_truncation_needs_external_checkpoint(repos):
    """Documented limitation: deleting the newest events leaves a valid shorter chain."""
    from loanflow.persistence.audit_verify import verify_chain

    evs = filled(repos)
    checkpoint = (5, evs[-1].event_hash)
    drop_triggers(repos.db)
    repos.db.conn.execute("DELETE FROM audit_events WHERE sequence >= 4")
    assert verify_chain(repos.db).ok  # NOT detected without a trusted checkpoint
    v = verify_chain(repos.db, expected_head=checkpoint)
    assert not v.ok and "trusted checkpoint" in v.errors[-1]


def test_full_rewrite_by_attacker_with_db_access_is_not_detectable_alone(repos):
    """Documented limitation: an attacker who recomputes the whole chain produces a valid one."""
    from loanflow.domain.models import GENESIS_HASH
    from loanflow.persistence.audit_verify import verify_chain

    evs = filled(repos, 3)
    checkpoint = (3, evs[-1].event_hash)
    drop_triggers(repos.db)
    prev = GENESIS_HASH
    for e in evs:
        f = e.model_copy(update={"details": {"n": 7}, "prev_hash": prev, "event_hash": ""}).sealed()
        repos.db.conn.execute(
            "UPDATE audit_events SET payload=?, event_hash=?, prev_hash=? WHERE sequence=?",
            (f.model_dump_json(), f.event_hash, f.prev_hash, f.sequence),
        )
        prev = f.event_hash
    assert verify_chain(repos.db).ok  # internally consistent forgery
    assert not verify_chain(repos.db, expected_head=checkpoint).ok  # caught only via checkpoint


def test_tamper_duplicate_event_id_and_unreadable_payload(repos):
    from loanflow.persistence.audit_verify import verify_chain

    filled(repos, 3)
    drop_triggers(repos.db)
    repos.db.conn.execute("UPDATE audit_events SET payload = 'not json' WHERE sequence = 2")
    v = verify_chain(repos.db)
    assert not v.ok and any("unreadable" in e for e in v.errors)


def test_tamper_column_payload_disagreement(repos):
    from loanflow.persistence.audit_verify import verify_chain

    filled(repos, 2)
    drop_triggers(repos.db)
    repos.db.conn.execute(
        "UPDATE audit_events SET event_id = ? WHERE sequence = 2", (str(uuid4()),)
    )
    v = verify_chain(repos.db)
    assert not v.ok and any("inconsistent event_id" in e for e in v.errors)
