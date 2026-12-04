"""Audit-chain tamper detection beyond a changed row (test_core covers UPDATE).

Each test simulates a database administrator who has disabled the append-only trigger, then restores the shared test
database so later tests see an intact chain. One assertion documents a REMAINING LIMIT: without an externally recorded anchor,
deletion of the newest entries is undetectable (with an anchor it is caught).
"""
from datetime import datetime, timezone

import pytest
from sqlalchemy import select, text

from app.models.audit import AuditLog, immutability_ddl
from app.services import audit
from tests.conftest import owner_session

COLS = [c.name for c in AuditLog.__table__.columns]


def _guard(db, on: bool) -> None:
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text(f"ALTER TABLE audit_logs {'ENABLE' if on else 'DISABLE'} TRIGGER audit_no_mutation"))
    elif on:
        for stmt in immutability_ddl("sqlite"):
            db.execute(text(stmt))
    else:
        db.execute(text("DROP TRIGGER audit_no_update"))
        db.execute(text("DROP TRIGGER audit_no_delete"))


@pytest.fixture()
def seeded(client, tokens):
    """Ensure a chain with several entries exists (the login fixture already wrote some)."""
    with owner_session() as db:
        for i in range(3):
            audit.record(db, "tamper.seed", entity_type="t", entity_id=i)
        db.commit()
        assert audit.verify_chain(db) == (True, None)


def _snapshot(db, row_id):
    r = db.get(AuditLog, row_id)
    return {c: getattr(r, c) for c in COLS}


def test_deleted_middle_row_is_detected(seeded):
    with owner_session() as db:
        ids = list(db.scalars(select(AuditLog.id).order_by(AuditLog.id)))
        mid, nxt = ids[len(ids) // 2], ids[len(ids) // 2 + 1]
        snap = _snapshot(db, mid)
        _guard(db, False)
        db.execute(text("DELETE FROM audit_logs WHERE id=:i"), {"i": mid})
        db.commit()
        try:
            assert audit.verify_chain(db) == (False, nxt)  # the row after the gap no longer links
        finally:
            db.add(AuditLog(**snap))
            _guard(db, True)
            db.commit()
        assert audit.verify_chain(db) == (True, None)


def test_forged_entry_with_wrong_hash_is_detected(seeded):
    with owner_session() as db:
        last = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(1)).one()
        forged = AuditLog(ts=datetime.now(timezone.utc), action="forged", prev_hash=last.hash, hash="f" * 64)
        db.add(forged)
        db.commit()
        try:
            assert audit.verify_chain(db) == (False, forged.id)
        finally:
            _guard(db, False)
            db.execute(text("DELETE FROM audit_logs WHERE id=:i"), {"i": forged.id})
            _guard(db, True)
            db.commit()
        assert audit.verify_chain(db) == (True, None)


def test_deleting_the_newest_entries_is_invisible_to_the_chain_but_caught_by_an_anchor(seeded):
    """A hash chain cannot prove the tail is complete; an anchor recorded outside the database can."""
    with owner_session() as db:
        anchor_id, anchor_hash, _ = audit.current_anchor(db)
        snap = _snapshot(db, anchor_id)
        _guard(db, False)
        db.execute(text("DELETE FROM audit_logs WHERE id=:i"), {"i": anchor_id})
        db.commit()
        try:
            assert audit.verify_chain(db) == (True, None)  # KNOWN LIMIT: without an anchor this is undetectable
            res = audit.verify_detail(db, (anchor_id, anchor_hash))
            assert res.ok is False and res.anchor_status == "missing"
        finally:
            db.add(AuditLog(**snap))
            _guard(db, True)
            db.commit()
        assert audit.verify_detail(db, (anchor_id, anchor_hash)).ok is True


def test_anchor_detects_a_rewritten_entry_at_the_anchored_position(seeded):
    with owner_session() as db:
        aid, ahash, _ = audit.current_anchor(db)
        assert audit.verify_detail(db, (aid, "0" * 64)).anchor_status == "mismatch"


def test_correctly_hashed_forged_entry_without_the_key_is_now_detected(seeded):
    """Previously a documented limitation: anyone with INSERT could append a valid-looking entry. With the keyed MAC they cannot."""
    with owner_session() as db:
        last = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(1)).one()
        ts = datetime.now(timezone.utc)
        h = audit._digest(last.hash, ts, None, "forged.but.valid", None, None, None, None)
        for mac, why in ((None, "unkeyed entry after keyed"), (audit._mac("some-other-key-" + "y" * 24, h), "MAC does not verify")):
            fake = AuditLog(ts=ts, action="forged.but.valid", prev_hash=last.hash, hash=h, mac=mac)
            db.add(fake)
            db.commit()
            try:
                res = audit.verify_detail(db)
                assert res.ok is False and res.first_bad_id == fake.id and why in res.reason
            finally:
                _guard(db, False)
                db.execute(text("DELETE FROM audit_logs WHERE id=:i"), {"i": fake.id})
                _guard(db, True)
                db.commit()
        assert audit.verify_chain(db) == (True, None)
