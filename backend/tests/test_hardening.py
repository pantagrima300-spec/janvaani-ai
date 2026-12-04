import pytest

from app.core.config import Settings
from app.core.passwords import check_password
from app.core.ratelimit import login_limiter
from app.models.user import Role

LOGIN = "/api/v1/auth/login"


@pytest.fixture()
def fresh_limiter():
    login_limiter.clear()
    yield
    login_limiter.clear()


def test_login_locks_after_repeated_failures_even_for_correct_password(client, tokens, fresh_limiter):
    email = "super_admin@test.in"
    for _ in range(5):
        assert client.post(LOGIN, data={"username": email, "password": "nope-nope-nope"}).status_code == 401
    r = client.post(LOGIN, data={"username": email, "password": "correct-horse-battery"})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0


def test_lockout_is_per_email_so_other_accounts_still_work(client, tokens, fresh_limiter):
    for _ in range(5):
        client.post(LOGIN, data={"username": "analyst@test.in", "password": "nope-nope-nope"})
    ok = client.post(LOGIN, data={"username": "department_admin@test.in", "password": "correct-horse-battery"})
    assert ok.status_code == 200


def test_success_resets_the_counter(client, tokens, fresh_limiter):
    email = "department_admin@test.in"
    for _ in range(4):
        client.post(LOGIN, data={"username": email, "password": "nope-nope-nope"})
    assert client.post(LOGIN, data={"username": email, "password": "correct-horse-battery"}).status_code == 200
    for _ in range(4):
        assert client.post(LOGIN, data={"username": email, "password": "nope-nope-nope"}).status_code == 401


def test_password_spraying_across_emails_hits_the_ip_cap(client, tokens, fresh_limiter):
    codes = [client.post(LOGIN, data={"username": f"u{i}@test.in", "password": "nope-nope-nope"}).status_code for i in range(32)]
    assert codes[:30] == [401] * 30 and codes[30] == 429


def test_security_headers_present(client):
    r = client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert "strict-transport-security" not in r.headers  # test env is not production
    assert client.get("/api/v1/auth/me").headers["cache-control"] == "no-store"


def test_docs_disabled_in_production_unless_enabled():
    prod = Settings(environment="production", secret_key="x" * 40)
    assert prod.docs_enabled is False
    assert Settings(environment="production", secret_key="x" * 40, enable_api_docs=True).docs_enabled is True
    assert Settings(environment="development").docs_enabled is True


def test_ready_reports_migrated_schema(client):
    assert client.get("/ready").json() == {"status": "ready"}


@pytest.mark.parametrize("pw,ok", [
    ("short", False), ("1234567890123", False), ("aaaaaaaaaaaa", False), ("Password123", False),
    ("rahul.sharma-2026", False), ("correct-horse-battery", True), ("longenough123", True),
])
def test_password_policy(pw, ok):
    assert (check_password(pw, "rahul.sharma@x.in") is None) is ok


def test_api_rejects_weak_password(client, tokens):
    r = client.post("/api/v1/users", headers=tokens[Role.SUPER_ADMIN],
                    json={"email": "weak@test.in", "full_name": "W", "role": "analyst", "department_id": 1})
    token = r.json()["activation"]["token"]
    r = client.post("/api/v1/auth/set-password", json={"token": token, "new_password": "1234567890"})
    assert r.status_code == 422 and "digits only" in r.text


def test_upload_content_is_checked_not_just_extension(client, tokens):
    h = tokens[Role.DEPARTMENT_ADMIN]
    fake = client.post("/api/v1/knowledge/documents", headers=h, data={"title": "Fake pdf"},
                       files={"file": ("x.pdf", b"MZ not a pdf at all", "application/pdf")})
    assert fake.status_code == 422 and "PDF" in fake.text
    binary = client.post("/api/v1/knowledge/documents", headers=h, data={"title": "Binary txt"},
                         files={"file": ("x.txt", b"abc\x00\x01def", "text/plain")})
    assert binary.status_code == 422


def test_audit_chain_cannot_fork(client, tokens):
    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError

    from app.core.db import SessionLocal
    from app.models.audit import AuditLog
    with SessionLocal() as db:
        last = db.scalar(select(AuditLog).order_by(AuditLog.id.desc()).limit(1))
        from app.services import audit
        row = audit.record(db, "fork.attempt")
        db.rollback()
        with pytest.raises(IntegrityError):  # a second successor of the same head must be rejected
            db.add(AuditLog(ts=last.ts, action="fork.attempt", prev_hash=last.prev_hash, hash="f" * 64))
            db.flush()
        db.rollback()
        assert row is not None


def test_unhandled_errors_do_not_leak_details(client):
    from fastapi.testclient import TestClient

    from app.main import app

    @app.get("/__boom", include_in_schema=False)
    def boom():
        raise RuntimeError("secret-internal-detail /srv/app/x.py")

    try:
        r = TestClient(app, raise_server_exceptions=False).get("/__boom")
    finally:
        app.router.routes[:] = [rt for rt in app.router.routes if getattr(rt, "path", "") != "/__boom"]
    assert r.status_code == 500 and r.json() == {"detail": "Internal server error"}
    assert "secret-internal-detail" not in r.text
    assert r.headers["x-content-type-options"] == "nosniff"


def test_cors_allows_only_the_configured_origin(client):
    ok = client.options("/api/v1/auth/me", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"})
    bad = client.options("/api/v1/auth/me", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "access-control-allow-origin" not in bad.headers
