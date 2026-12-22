import json
from datetime import datetime
from uuid import uuid4

import pytest

from loanflow.audit_cli import main as audit_main
from loanflow.domain.enums import ActorType, AuditEventType
from loanflow.domain.models import AuditEvent
from loanflow.integrations.redaction import redact
from loanflow.persistence.audit_checkpoint import (
    KEY_ENV,
    CheckpointError,
    LocalFileCheckpointPublisher,
    key_from_env,
    publish_checkpoint,
    verify_against_checkpoints,
)
from loanflow.persistence.container import Repositories
from loanflow.persistence.db import Database
from loanflow.timeutil import DUBAI_TZ

KEY = b"unit-test-key-0123456789"
NOW = datetime(2026, 1, 15, 10, 0, tzinfo=DUBAI_TZ)


def ev(n=0):
    return AuditEvent(event_id=uuid4(), application_id=None, timestamp=NOW,
                      event_type=AuditEventType.WORKFLOW_CHECKPOINT, actor_type=ActorType.SYSTEM,
                      actor_id="system", details={"n": n})  # fmt: skip


@pytest.fixture
def env(tmp_path):
    db = Database(tmp_path / "loanflow.db")
    repos = Repositories.sqlite(db)
    pub = LocalFileCheckpointPublisher(tmp_path / "anchor", KEY)
    yield repos, db, pub, tmp_path
    db.conn.close()


def fill(repos, n, start=0):
    for i in range(start, start + n):
        repos.audit.append(ev(i))


def drop_triggers(db):
    for (name,) in db.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger'"
    ).fetchall():
        db.conn.execute(f"DROP TRIGGER {name}")


def test_publish_and_verify_roundtrip(env):
    repos, db, pub, _ = env
    fill(repos, 5)
    cp = publish_checkpoint(db, pub, lambda: NOW)
    assert cp.sequence == 5 and cp.prev_mac == "0" * 64
    fill(repos, 3, 5)  # the log may legitimately grow past the last checkpoint
    cp2 = publish_checkpoint(db, pub, lambda: NOW)
    assert cp2.prev_mac == cp.mac
    res = verify_against_checkpoints(db, pub)
    assert res.ok and res.checkpoints_checked == 2 and res.latest_checkpoint_sequence == 8
    assert not res.truncation_detected


def test_no_checkpoints_yet_is_ok_but_reported(env):
    repos, db, pub, _ = env
    fill(repos, 2)
    res = verify_against_checkpoints(db, pub)
    assert res.ok and res.checkpoints_checked == 0 and res.latest_checkpoint_sequence is None


def test_tail_truncation_is_detected_against_checkpoint(env):
    repos, db, pub, _ = env
    fill(repos, 6)
    publish_checkpoint(db, pub, lambda: NOW)
    drop_triggers(db)  # a privileged attacker bypasses the append-only triggers
    db.conn.execute("DELETE FROM audit_events WHERE sequence > 3")
    # the chain alone looks perfectly healthy ...
    from loanflow.persistence.audit_verify import verify_chain

    assert verify_chain(db).ok
    # ... but the independent checkpoint exposes the truncation
    res = verify_against_checkpoints(db, pub)
    assert not res.ok and res.truncation_detected and res.chain_ok
    assert any("TRUNCATION" in e for e in res.errors)


def test_full_consistent_rewrite_is_detected(env):
    repos, db, pub, _ = env
    fill(repos, 4)
    publish_checkpoint(db, pub, lambda: NOW)
    drop_triggers(db)
    db.conn.execute("DELETE FROM audit_events")
    fresh = Repositories.sqlite(db, run_migrations=False)
    fill(fresh, 4, 100)  # attacker recomputes a valid chain with different content
    res = verify_against_checkpoints(db, pub)
    assert res.chain_ok and not res.ok and any("rewritten" in e for e in res.errors)


def test_forged_and_reordered_checkpoints_are_detected(env):
    repos, db, pub, tmp = env
    fill(repos, 2)
    publish_checkpoint(db, pub, lambda: NOW)
    fill(repos, 2, 2)
    publish_checkpoint(db, pub, lambda: NOW)
    lines = pub.path.read_text(encoding="utf-8").splitlines()
    # altered content keeps a stale mac
    forged = json.loads(lines[0])
    forged["event_hash"] = "f" * 64
    pub.path.write_text(json.dumps(forged) + "\n" + lines[1] + "\n", encoding="utf-8")
    res = verify_against_checkpoints(db, pub)
    assert not res.ok and any("authentication failed" in e for e in res.errors)
    # a checkpoint removed from the middle breaks the link
    pub.path.write_text(lines[1] + "\n", encoding="utf-8")
    assert any("broken link" in e for e in verify_against_checkpoints(db, pub).errors)
    # wrong key cannot validate genuine entries
    pub.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    other = LocalFileCheckpointPublisher(tmp / "anchor", b"another-key-0123456789")
    assert not verify_against_checkpoints(db, other).ok
    # garbage line
    pub.path.write_text("not json\n", encoding="utf-8")
    bad = verify_against_checkpoints(db, pub)
    assert not bad.ok and bad.checkpoints_checked == 0 and "unreadable" in bad.errors[0]


def test_non_increasing_sequence_is_rejected(env):
    repos, db, pub, _ = env
    fill(repos, 2)
    publish_checkpoint(db, pub, lambda: NOW)
    with pytest.raises(CheckpointError, match="increase"):
        publish_checkpoint(db, pub, lambda: NOW)  # no new events since last checkpoint
    lines = pub.path.read_text(encoding="utf-8").splitlines()
    pub.path.write_text("\n".join([lines[0], lines[0]]) + "\n", encoding="utf-8")
    assert any("not increasing" in e for e in verify_against_checkpoints(db, pub).errors)


def test_refuses_to_anchor_a_corrupt_or_empty_log(env):
    repos, db, pub, _ = env
    with pytest.raises(CheckpointError, match="empty"):
        publish_checkpoint(db, pub)
    fill(repos, 3)
    drop_triggers(db)
    db.conn.execute("UPDATE audit_events SET event_hash = ? WHERE sequence = 2", ("0" * 64,))
    with pytest.raises(CheckpointError, match="refusing"):
        publish_checkpoint(db, pub)
    assert not pub.path.exists()


def test_key_handling():
    with pytest.raises(CheckpointError):
        LocalFileCheckpointPublisher("x", b"short")
    with pytest.raises(CheckpointError):
        key_from_env({})
    assert key_from_env({KEY_ENV: "k" * 20}) == b"k" * 20


# ---------- CLI ----------
def test_cli_verify_publish_and_failure_exit_codes(env, capsys):
    repos, db, pub, tmp = env
    fill(repos, 4)
    dbp, anchor, e = str(tmp / "loanflow.db"), str(tmp / "anchor"), {KEY_ENV: KEY.decode()}
    assert audit_main(["verify", "--db", dbp], e) == 0
    assert audit_main(["verify", "--db", dbp, "--json"], e) == 0
    capsys.readouterr()
    assert audit_main(["publish", "--db", dbp, "--checkpoint-dir", anchor], e) == 0
    assert audit_main(["verify", "--db", dbp, "--checkpoint-dir", anchor], e) == 0
    assert "VERIFIED" in capsys.readouterr().out
    assert audit_main(["verify", "--db", dbp, "--checkpoint-dir", anchor, "--json"], e) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    drop_triggers(db)
    db.conn.execute("DELETE FROM audit_events WHERE sequence = 4")
    assert audit_main(["verify", "--db", dbp, "--checkpoint-dir", anchor], e) == 1
    assert "TRUNCATION" in capsys.readouterr().out
    db.conn.execute("UPDATE audit_events SET event_hash = ? WHERE sequence = 2", ("1" * 64,))
    assert audit_main(["verify", "--db", dbp], e) == 1  # chain-only mode catches tampering too


def test_cli_configuration_errors(env, capsys):
    _, _, _, tmp = env
    dbp, anchor = str(tmp / "loanflow.db"), str(tmp / "anchor")
    assert audit_main(["verify", "--db", str(tmp / "missing.db")], {}) == 2
    assert audit_main(["verify", "--db", dbp, "--checkpoint-dir", anchor], {}) == 2  # no key
    assert "must be set" in capsys.readouterr().err
    assert (
        audit_main(["publish", "--db", dbp, "--checkpoint-dir", anchor], {KEY_ENV: "k" * 20}) == 1
    )  # empty log
    assert audit_main(["nonsense"], {}) == 2
    assert audit_main(["--help"], {}) == 0


# ---------- redaction ----------
def test_redaction_blanks_sensitive_keys_and_scrubs_strings():
    payload = {
        "full_name": "Alpha Testcase", "applicant_ref": "SYN-000123", "status": "verified",
        "nested": [{"declared_monthly_income": "20000", "note": "see SYN-IDV-ABCD1234 token=abc123"}],
        "n": 3,
    }  # fmt: skip
    out = redact(payload)
    flat = json.dumps(out)
    assert out["full_name"] == "[REDACTED]" and out["applicant_ref"] == "[REDACTED]"
    assert out["status"] == "verified" and out["n"] == 3
    assert "20000" not in flat and "SYN-IDV-ABCD1234" not in flat and "abc123" not in flat
    assert "SYN-***" in flat
