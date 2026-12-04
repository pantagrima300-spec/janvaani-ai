"""Authentication, authorisation and account lifecycle. The permission matrix below is written out by hand on purpose:
it is the specification, and must not be derived from the code under test."""
import itertools
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.ratelimit import login_limiter
from app.models.audit import AuditLog
from app.models.intel import Department
from app.models.user import PasswordToken, Role, User
from tests.conftest import PW, make_user

API = "/api/v1"
SA, DA, OF, AN, RV = Role.SUPER_ADMIN, Role.DEPARTMENT_ADMIN, Role.OFFICIAL, Role.ANALYST, Role.REVIEWER
_n = itertools.count(1)

ENDPOINTS = {
    "draft_create": ("POST", "/drafts", {"title": "Notice about roads", "body": "Body text.", "format": "press_note"}),
    "draft_review": ("POST", "/drafts/999999/review", {"decision": "forward"}),
    "draft_approve": ("POST", "/drafts/999999/approve", {"decision": "approve"}),
    "draft_publish": ("POST", "/drafts/999999/publish", None),
    "draft_export": ("GET", "/drafts/999999/export", None),
    "ingest_source": ("POST", "/intel/sources/999999/ingest", None),
    "issue_patch": ("PATCH", "/issues/999999", {"title": "x"}),
    "source_create": ("POST", "/intel/sources", {}),
    "district_create": ("POST", "/districts", {}),
    "kb_delete": ("DELETE", "/knowledge/documents/999999", None),
    "admin_settings": ("GET", "/admin/settings", None),
    "audit_list": ("GET", "/audit", None),
    "department_create": ("POST", "/departments", {}),
    "department_patch": ("PATCH", "/departments/999999", {"name": "Renamed"}),
    "users_list": ("GET", "/users", None),
}
ALLOWED = {
    "draft_create": {SA, DA, OF, AN},
    "draft_review": {SA, DA, RV},
    "draft_approve": {SA, RV},
    "draft_publish": {SA, RV},
    "draft_export": {SA, DA, OF, RV},
    "ingest_source": {SA, DA, OF},
    "issue_patch": {SA, DA, OF},
    "source_create": {SA},
    "district_create": {SA},
    "kb_delete": {SA},
    "admin_settings": {SA},
    "audit_list": {SA},
    "department_create": {SA},
    "department_patch": {SA, DA},
    "users_list": {SA, DA},
}


def _call(client, key, headers=None):
    method, path, body = ENDPOINTS[key]
    return client.request(method, API + path, headers=headers or {}, json=body)


@pytest.fixture(autouse=True)
def _fresh_limiter():
    login_limiter.clear()
    yield
    login_limiter.clear()


def _login(client, email, password=PW):
    r = client.post(f"{API}/auth/login", data={"username": email, "password": password})
    return r


def _headers(client, email, password=PW):
    r = _login(client, email, password)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _user(client, role, **kw):
    email = f"acct{next(_n)}@test.in"
    u = make_user(email, role, **kw)
    return u, _headers(client, email) if kw.get("verified", True) and kw.get("active", True) else None


def _dept_id(code):
    with SessionLocal() as db:
        return db.scalar(select(Department.id).where(Department.code == code))


def _audit(client, tokens, action):
    return client.get(f"{API}/audit?action={action}&limit=200", headers=tokens[SA]).json()


# ---------- the matrix ----------
@pytest.mark.parametrize("key", sorted(ENDPOINTS))
def test_unauthenticated_requests_are_refused(client, key):
    assert _call(client, key).status_code == 401


@pytest.mark.parametrize("key", sorted(ENDPOINTS))
@pytest.mark.parametrize("role", list(Role), ids=lambda r: r.value)
def test_permission_matrix(client, tokens, key, role):
    r = _call(client, key, tokens[role])
    if role in ALLOWED[key]:
        assert r.status_code not in (401, 403), f"{role.value} should reach {key}: {r.status_code} {r.text[:120]}"
    else:
        assert r.status_code == 403, f"{role.value} must be refused {key}: {r.status_code} {r.text[:120]}"


def test_refusals_are_audited(client, tokens):
    assert _call(client, "audit_list", tokens[AN]).status_code == 403
    entries = _audit(client, tokens, "auth.access_denied")
    assert any(e["details"]["path"] == "/api/v1/audit" and e["details"]["role"] == "analyst" for e in entries)


# ---------- provisioning, activation, verification ----------
def test_new_account_cannot_sign_in_until_activated_and_verified(client, tokens):
    admin = tokens[SA]
    email = f"newhire{next(_n)}@test.in"
    r = client.post(f"{API}/users", headers=admin, json={"email": email, "full_name": "New Hire", "role": "official",
                                                         "department_id": _dept_id("IPRD")})
    assert r.status_code == 201, r.text
    uid, token = r.json()["user"]["id"], r.json()["activation"]["token"]
    assert r.json()["user"]["status"] == "pending_verification" and "password" not in r.text.lower().replace("activation", "")
    assert _login(client, email, "anything-at-all-123").status_code == 401  # no usable password yet

    assert client.post(f"{API}/auth/set-password", json={"token": token, "new_password": "1234567890"}).status_code == 422  # weak
    assert client.post(f"{API}/auth/set-password", json={"token": token, "new_password": "A-strong-passphrase-9"}).status_code == 204
    assert client.post(f"{API}/auth/set-password", json={"token": token, "new_password": "Another-strong-pass-9"}).status_code == 400  # single use

    blocked = _login(client, email, "A-strong-passphrase-9")
    assert blocked.status_code == 403 and "awaiting verification" in blocked.json()["detail"]

    assert client.post(f"{API}/users/{uid}/verify", headers=admin, json={"note": "x"}).status_code == 422  # a real note is required
    ok = client.post(f"{API}/users/{uid}/verify", headers=admin, json={"note": "Employee ID checked against roster"})
    assert ok.status_code == 200 and ok.json()["status"] == "active"
    assert client.post(f"{API}/users/{uid}/verify", headers=admin, json={"note": "Checked again"}).status_code == 409
    assert _login(client, email, "A-strong-passphrase-9").status_code == 200

    v = [e for e in _audit(client, tokens, "user.verify") if e["entity_id"] == str(uid)]
    assert v and v[0]["details"]["note"] == "Employee ID checked against roster"


def test_activation_token_is_stored_hashed_and_expires(client, tokens):
    r = client.post(f"{API}/users", headers=tokens[SA], json={"email": f"exp{next(_n)}@test.in", "full_name": "E", "role": "analyst",
                                                              "department_id": _dept_id("IPRD")})
    token, uid = r.json()["activation"]["token"], r.json()["user"]["id"]
    with SessionLocal() as db:
        rec = db.scalar(select(PasswordToken).where(PasswordToken.user_id == uid))
        assert token not in rec.token_hash and len(rec.token_hash) == 64
        rec.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    assert client.post(f"{API}/auth/set-password", json={"token": token, "new_password": "A-strong-passphrase-9"}).status_code == 400


def test_unknown_tokens_are_throttled(client):
    codes = [client.post(f"{API}/auth/set-password", json={"token": "x" * 43, "new_password": "A-strong-passphrase-9"}).status_code
             for _ in range(get_settings().login_max_failures + 2)]
    assert codes[0] == 400 and codes[-1] == 429


def test_self_verification_and_unknown_department_rejected(client, tokens):
    me = client.get(f"{API}/auth/me", headers=tokens[SA]).json()
    assert client.post(f"{API}/users/{me['id']}/verify", headers=tokens[SA], json={"note": "I vouch for myself"}).status_code == 403
    r = client.post(f"{API}/users", headers=tokens[SA], json={"email": "nodept@test.in", "full_name": "N", "role": "official"})
    assert r.status_code == 422
    r = client.post(f"{API}/users", headers=tokens[SA], json={"email": "baddept@test.in", "full_name": "N", "role": "official", "department_id": 99999})
    assert r.status_code == 422


# ---------- department administrators ----------
def test_department_admin_is_confined_to_own_department(client, tokens):
    with SessionLocal() as db:
        other = db.scalar(select(Department).where(Department.code != "IPRD").order_by(Department.id))
        other_id = other.id
    mine = _dept_id("IPRD")
    da_user, da_headers = _user(client, DA)
    assert da_user.department_id == mine

    ok = client.post(f"{API}/users", headers=da_headers, json={"email": f"own{next(_n)}@test.in", "full_name": "O", "role": "reviewer", "department_id": mine})
    assert ok.status_code == 201
    uid = ok.json()["user"]["id"]
    assert client.post(f"{API}/users", headers=da_headers, json={"email": f"x{next(_n)}@test.in", "full_name": "O", "role": "official", "department_id": other_id}).status_code == 403
    assert client.post(f"{API}/users", headers=da_headers, json={"email": f"x{next(_n)}@test.in", "full_name": "O", "role": "department_admin", "department_id": mine}).status_code == 403
    assert client.post(f"{API}/users", headers=da_headers, json={"email": f"x{next(_n)}@test.in", "full_name": "O", "role": "super_admin"}).status_code == 403

    listed = client.get(f"{API}/users", headers=da_headers).json()
    assert uid in {u["id"] for u in listed} and all(u["department_id"] == mine and u["role"] in ("official", "analyst", "reviewer") for u in listed)

    sa_id = client.get(f"{API}/auth/me", headers=tokens[SA]).json()["id"]
    for call in (lambda: client.patch(f"{API}/users/{sa_id}", headers=da_headers, json={"full_name": "Hacked"}),
                 lambda: client.post(f"{API}/users/{sa_id}/reset-token", headers=da_headers),
                 lambda: client.post(f"{API}/users/{sa_id}/verify", headers=da_headers, json={"note": "should not work"})):
        assert call().status_code == 404

    assert client.patch(f"{API}/users/{uid}", headers=da_headers, json={"role": "department_admin"}).status_code == 403
    assert client.patch(f"{API}/users/{uid}", headers=da_headers, json={"department_id": other_id}).status_code == 403
    assert client.patch(f"{API}/users/{uid}", headers=da_headers, json={"full_name": "Renamed"}).status_code == 200

    outsider = make_user(f"out{next(_n)}@test.in", OF, department="PWD") if _dept_id("PWD") else None
    if outsider:
        assert client.patch(f"{API}/users/{outsider.id}", headers=da_headers, json={"full_name": "x"}).status_code == 404


def test_department_admin_edits_only_own_department_settings(client, tokens):
    mine = _dept_id("IPRD")
    _, da_headers = _user(client, DA)
    assert client.patch(f"{API}/departments/{mine}", headers=da_headers, json={"name": "IPRD (renamed)"}).status_code == 200
    assert client.patch(f"{API}/departments/{mine}", headers=da_headers, json={"is_active": False}).status_code == 403
    with SessionLocal() as db:
        other = db.scalar(select(Department.id).where(Department.id != mine))
    assert client.patch(f"{API}/departments/{other}", headers=da_headers, json={"name": "Not mine"}).status_code == 404
    client.patch(f"{API}/departments/{mine}", headers=tokens[SA], json={"name": "Information & Public Relations Department"})


# ---------- sessions ----------
def test_logout_ends_the_session_everywhere(client, tokens):
    user, h1 = _user(client, OF)
    h2 = _headers(client, user.email)
    assert client.get(f"{API}/auth/me", headers=h1).status_code == 200
    assert client.post(f"{API}/auth/logout", headers=h1).status_code == 204
    assert client.get(f"{API}/auth/me", headers=h1).status_code == 401
    assert client.get(f"{API}/auth/me", headers=h2).status_code == 401
    assert any(e["entity_id"] == str(user.id) for e in _audit(client, tokens, "auth.logout"))


def test_token_without_version_or_signed_with_another_key_is_rejected(client):
    user, _ = _user(client, OF)
    secret = get_settings().secret_key
    exp = datetime.now(timezone.utc) + timedelta(minutes=5)
    legacy = jwt.encode({"sub": str(user.id), "role": "official", "exp": exp}, secret, algorithm="HS256")
    forged = jwt.encode({"sub": str(user.id), "role": "official", "ver": 0, "exp": exp}, "not-the-secret-" * 4, algorithm="HS256")
    expired = jwt.encode({"sub": str(user.id), "role": "official", "ver": 0, "exp": datetime.now(timezone.utc) - timedelta(seconds=5)}, secret, algorithm="HS256")
    for tok in (legacy, forged, expired):
        assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_suspension_and_role_change_end_existing_sessions(client, tokens):
    user, h = _user(client, OF)
    assert client.patch(f"{API}/users/{user.id}", headers=tokens[SA], json={"role": "analyst"}).status_code == 200
    assert client.get(f"{API}/auth/me", headers=h).status_code == 401  # must sign in again with the new role
    h = _headers(client, user.email)
    assert client.get(f"{API}/auth/me", headers=h).json()["role"] == "analyst"
    assert client.patch(f"{API}/users/{user.id}", headers=tokens[SA], json={"is_active": False}).status_code == 200
    assert client.get(f"{API}/auth/me", headers=h).status_code == 401
    blocked = _login(client, user.email)
    assert blocked.status_code == 403 and "suspended" in blocked.json()["detail"]
    assert client.patch(f"{API}/users/{user.id}", headers=tokens[SA], json={"is_active": True}).status_code == 200
    assert _login(client, user.email).status_code == 200


def test_unverified_and_suspended_users_cannot_use_existing_tokens(client):
    user, h = _user(client, OF)
    with SessionLocal() as db:
        db.get(User, user.id).verified_at = None
        db.commit()
    assert client.get(f"{API}/auth/me", headers=h).status_code == 401


# ---------- passwords ----------
def test_change_password(client, tokens):
    user, h = _user(client, AN)
    assert client.post(f"{API}/auth/change-password", headers=h, json={"current_password": "wrong-wrong-wrong", "new_password": "Brand-new-passphrase-1"}).status_code == 400
    assert client.post(f"{API}/auth/change-password", headers=h, json={"current_password": PW, "new_password": "1234567890"}).status_code == 422
    assert client.post(f"{API}/auth/change-password", headers=h, json={"current_password": PW, "new_password": PW}).status_code == 422
    r = client.post(f"{API}/auth/change-password", headers=h, json={"current_password": PW, "new_password": "Brand-new-passphrase-1"})
    assert r.status_code == 200
    assert client.get(f"{API}/auth/me", headers=h).status_code == 401  # old token is dead
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).status_code == 200
    assert _login(client, user.email, PW).status_code == 401
    assert _login(client, user.email, "Brand-new-passphrase-1").status_code == 200
    assert any(e["entity_id"] == str(user.id) for e in _audit(client, tokens, "auth.password_change"))
    assert any(e["entity_id"] == str(user.id) for e in _audit(client, tokens, "auth.password_change_failed"))


def test_administrator_issued_reset(client, tokens):
    user, h = _user(client, OF)
    r = client.post(f"{API}/users/{user.id}/reset-token", headers=tokens[SA])
    assert r.status_code == 200 and r.json()["purpose"] == "reset"
    token = r.json()["token"]
    assert client.post(f"{API}/auth/set-password", json={"token": token, "new_password": "Reset-passphrase-77"}).status_code == 204
    assert client.get(f"{API}/auth/me", headers=h).status_code == 401
    assert _login(client, user.email, PW).status_code == 401
    assert _login(client, user.email, "Reset-passphrase-77").status_code == 200
    again = client.post(f"{API}/users/{user.id}/reset-token", headers=tokens[SA]).json()["token"]
    newer = client.post(f"{API}/users/{user.id}/reset-token", headers=tokens[SA]).json()["token"]
    assert client.post(f"{API}/auth/set-password", json={"token": again, "new_password": "Reset-passphrase-78"}).status_code == 400  # superseded
    assert client.post(f"{API}/auth/set-password", json={"token": newer, "new_password": "Reset-passphrase-78"}).status_code == 204
    entries = _audit(client, tokens, "auth.reset_issued")
    assert entries and "token" not in str(entries[0]["details"])


def test_nobody_can_reset_their_own_password_through_the_admin_endpoint(client):
    user, h = _user(client, DA)
    assert client.post(f"{API}/users/{user.id}/reset-token", headers=h).status_code == 403


# ---------- profile ----------
def test_profile_and_permissions_exposed_for_the_ui(client, tokens):
    me = client.get(f"{API}/auth/me", headers=tokens[RV]).json()
    assert "draft.approve" in me["permissions"] and "users.manage" not in me["permissions"]
    r = client.patch(f"{API}/auth/me", headers=tokens[RV], json={"full_name": "  Reviewer One  "})
    assert r.status_code == 200 and r.json()["full_name"] == "Reviewer One"
    assert client.patch(f"{API}/auth/me", headers=tokens[RV], json={"full_name": ""}).status_code == 422
    assert client.patch(f"{API}/auth/me", headers=tokens[RV], json={"full_name": "Reviewer One", "role": "super_admin"}).json()["role"] == "reviewer"  # extra fields ignored


def test_failed_logins_record_why_without_telling_the_client(client, tokens):
    user, _ = _user(client, OF)
    r = _login(client, user.email, "wrong-wrong-wrong")
    assert r.status_code == 401 and r.json()["detail"] == "Incorrect email or password"
    assert _login(client, "nobody@test.in", "wrong-wrong-wrong").json() == r.json()
    reasons = [e["details"]["reason"] for e in _audit(client, tokens, "auth.login_failed")]
    assert "bad_credentials" in reasons
    ids = [row.id for row in SessionLocal().scalars(select(AuditLog).where(AuditLog.action == "auth.login"))]
    assert ids
