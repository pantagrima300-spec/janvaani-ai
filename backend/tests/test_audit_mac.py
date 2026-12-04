"""Keyed MAC, legacy segment, key rotation and anchors, on an isolated throwaway SQLite database (no shared state, no triggers)."""
import pytest
from sqlalchemy.orm import Session

from app.core.db import Base, make_engine
from app.models.audit import AuditLog
from app.services import audit

K1, K2 = "k1-" + "a" * 40, "k2-" + "b" * 40


@pytest.fixture()
def db(tmp_path, monkeypatch):
    eng = make_engine(f"sqlite:///{tmp_path.as_posix()}/m.db")
    Base.metadata.create_all(eng)
    keys = {"cur": K1, "prev": []}
    monkeypatch.setattr(audit, "_keys", lambda: (keys["cur"], keys["prev"]))
    with Session(eng) as s:
        s.keys = keys
        yield s
    eng.dispose()


def add(db, n, tag="e"):
    for i in range(n):
        audit.record(db, f"{tag}.{i}", entity_type="t", entity_id=i)
    db.commit()


def test_entries_are_keyed_and_verify(db):
    add(db, 4)
    r = audit.verify_detail(db)
    assert (r.ok, r.entries, r.keyed_entries, r.legacy_entries) == (True, 4, 4, 0)
    assert all(row.mac and len(row.mac) == 64 for row in db.query(AuditLog))


def test_mac_does_not_depend_on_anything_stored_in_the_database(db):
    add(db, 1)
    row = db.query(AuditLog).one()
    assert row.mac == audit._mac(K1, row.hash) and row.mac != audit._mac(K2, row.hash)


def test_legacy_unkeyed_segment_then_keyed_segment(db):
    db.keys["cur"] = ""          # before the key existed
    add(db, 3, "legacy")
    db.keys["cur"] = K1          # key introduced later
    add(db, 2, "keyed")
    r = audit.verify_detail(db)
    assert (r.ok, r.legacy_entries, r.keyed_entries) == (True, 3, 2)


def test_unkeyed_entry_after_keyed_entries_is_rejected(db):
    add(db, 2)
    db.keys["cur"] = ""
    add(db, 1, "sneaky")          # written without the key
    db.keys["cur"] = K1
    r = audit.verify_detail(db)
    assert r.ok is False and "unkeyed entry after keyed" in r.reason


def test_changed_key_fails_until_old_key_is_listed(db):
    add(db, 3)
    db.keys["cur"] = K2
    assert audit.verify_detail(db).ok is False
    db.keys["prev"] = [K1]       # rotation: old key kept for verification
    assert audit.verify_detail(db).ok is True
    add(db, 1, "after")           # new entries use the new key
    assert audit.verify_detail(db).ok is True
    assert db.query(AuditLog).order_by(AuditLog.id.desc()).first().mac == audit._mac(K2, db.query(AuditLog).order_by(AuditLog.id.desc()).first().hash)


def test_keyed_entries_cannot_be_verified_without_a_key(db):
    add(db, 2)
    db.keys["cur"] = ""
    r = audit.verify_detail(db)
    assert r.ok is False and "AUDIT_HMAC_KEY is not configured" in r.reason


def test_forged_mac_value_is_rejected(db):
    add(db, 2)
    db.execute(AuditLog.__table__.update().where(AuditLog.id == 2).values(mac="0" * 64))  # no triggers on this scratch DB
    db.commit()
    r = audit.verify_detail(db)
    assert r.ok is False and r.first_bad_id == 2 and "MAC does not verify" in r.reason


def test_anchor_roundtrip_and_parsing(db):
    add(db, 3)
    aid, ahash, n = audit.current_anchor(db)
    assert n == 3 and audit.verify_detail(db, (aid, ahash)).anchor_status == "ok"
    assert audit.parse_anchor(f"{aid}:{ahash}") == (aid, ahash)
    for bad in ("", "5", "x:" + "a" * 64, "5:" + "g" * 64, "5:" + "a" * 63, "-1:" + "a" * 64):
        with pytest.raises(ValueError):
            audit.parse_anchor(bad)


def test_empty_log_has_no_anchor_and_verifies(db):
    assert audit.current_anchor(db) is None
    assert audit.verify_detail(db).ok is True


def test_production_requires_a_distinct_audit_key():
    from app.core.config import Settings

    base = dict(environment="production", secret_key="s" * 40)
    with pytest.raises(ValueError, match="AUDIT_HMAC_KEY"):
        Settings(**base, audit_hmac_key="")  # explicit: the test process itself has a key in its environment
    with pytest.raises(ValueError, match="AUDIT_HMAC_KEY"):
        Settings(**base, audit_hmac_key="short")
    with pytest.raises(ValueError, match="differ"):
        Settings(**base, audit_hmac_key="s" * 40)
    assert Settings(**base, audit_hmac_key="a" * 40).audit_hmac_key == "a" * 40
