import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from app.core.db import SessionLocal
from tests.conftest import disable_audit_guard, enable_audit_guard, owner_session
from app.models.user import Role

D, S, A = Role.SUPER_ADMIN, Role.DEPARTMENT_ADMIN, Role.ANALYST


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_thirteen_districts_seeded(client, tokens):
    r = client.get("/api/v1/districts", headers=tokens[A])
    assert len(r.json()) == 13


def test_auth_required(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/users", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_bad_login_rejected_and_audited(client, tokens):
    r = client.post("/api/v1/auth/login", data={"username": "analyst@test.in", "password": "wrong-password"})
    assert r.status_code == 401
    logs = client.get("/api/v1/audit?action=auth.login_failed", headers=tokens[D]).json()
    assert logs and logs[0]["details"]["email"] == "analyst@test.in"


def test_analyst_cannot_administer(client, tokens):
    assert client.get("/api/v1/users", headers=tokens[A]).status_code == 403
    assert client.get("/api/v1/audit", headers=tokens[A]).status_code == 403
    r = client.post("/api/v1/users", headers=tokens[A], json={"email": "x@test.in", "full_name": "X", "role": "analyst", "department_id": 1})
    assert r.status_code == 403


def test_department_admin_cannot_read_audit_or_create_admins(client, tokens):
    assert client.get("/api/v1/audit", headers=tokens[S]).status_code == 403
    r = client.post("/api/v1/users", headers=tokens[S], json={"email": "x@test.in", "full_name": "X", "role": "super_admin"})
    assert r.status_code in (403, 422)


def test_super_admin_user_lifecycle(client, tokens):
    h = tokens[D]
    r = client.post("/api/v1/users", headers=h, json={"email": "New@Test.in", "full_name": "New", "role": "analyst",
                                                      "department_id": 1, "district_id": 1})
    assert r.status_code == 201 and r.json()["user"]["email"] == "new@test.in" and r.json()["user"]["status"] == "pending_verification"
    uid = r.json()["user"]["id"]
    assert client.post("/api/v1/users", headers=h, json={"email": "new@test.in", "full_name": "N", "role": "analyst",
                                                         "department_id": 1}).status_code == 409
    assert client.post("/api/v1/users", headers=h, json={"email": "bad@test.in", "full_name": "N", "role": "analyst",
                                                         "department_id": 1, "district_id": 999}).status_code == 422
    r = client.patch(f"/api/v1/users/{uid}", headers=h, json={"is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    upd = client.get("/api/v1/audit?action=user.update", headers=h).json()
    assert upd[0]["details"]["diff"]["is_active"] == {"from": True, "to": False}


def test_stale_unvalidated_email_does_not_break_login_or_me(client):
    """Regression: a user inserted outside the API with a reserved-TLD email must still log in."""
    from datetime import datetime, timezone

    from app.core.security import hash_password
    from app.models.user import User

    with SessionLocal() as db:
        db.add(User(email="legacy@corp.test", full_name="L", hashed_password=hash_password("longenough123"),
                    role=Role.ANALYST, verified_at=datetime.now(timezone.utc)))
        db.commit()
    r = client.post("/api/v1/auth/login", data={"username": "legacy@corp.test", "password": "longenough123"})
    assert r.status_code == 200
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.status_code == 200 and me.json()["email"] == "legacy@corp.test"




def test_director_cannot_demote_self(client, tokens):
    me = client.get("/api/v1/auth/me", headers=tokens[D]).json()
    assert client.patch(f"/api/v1/users/{me['id']}", headers=tokens[D], json={"role": "analyst"}).status_code == 400
    assert client.patch(f"/api/v1/users/{me['id']}", headers=tokens[D], json={"is_active": False}).status_code == 400


def test_audit_chain_valid_then_blocks_tampering(client, tokens):
    r = client.get("/api/v1/audit/verify", headers=tokens[D]).json()
    assert r["ok"] is True and r["first_bad_id"] is None and r["keyed_entries"] > 0
    with SessionLocal() as db:
        with pytest.raises(DatabaseError):
            db.execute(text("UPDATE audit_logs SET action='x' WHERE id=1"))
        db.rollback()
        with pytest.raises(DatabaseError):
            db.execute(text("DELETE FROM audit_logs WHERE id=1"))
        db.rollback()


def test_chain_detects_tampering_if_triggers_bypassed(client, tokens):
    """Defence in depth: even a DB admin who drops the triggers is detected by the hash chain."""
    with owner_session() as db:
        disable_audit_guard(db)
        db.execute(text("UPDATE audit_logs SET action='forged' WHERE id=2"))
        db.commit()
    res = client.get("/api/v1/audit/verify", headers=tokens[D]).json()
    assert res["ok"] is False and res["first_bad_id"] == 2 and "altered" in res["reason"]
    # Restore the shared test DB so later tests see an intact chain.
    with owner_session() as db:
        db.execute(text("UPDATE audit_logs SET action='auth.login' WHERE id=2"))
        enable_audit_guard(db)
        db.commit()
    assert client.get("/api/v1/audit/verify", headers=tokens[D]).json()["ok"] is True
