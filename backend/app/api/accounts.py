"""Authentication, session control, account provisioning/verification and department administration.

Account lifecycle: an administrator provisions an account (no password) -> the person sets a password through a one-time
activation link -> an administrator records that they verified the person's identity and employment -> only then can they sign in.
"""
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import client_ip, get_current_user, require_permission
from app.core.config import get_settings
from app.core.db import get_db
from app.core.passwords import check_password
from app.core.permissions import DEPARTMENT_ASSIGNABLE, Perm, Role
from app.core.ratelimit import login_limiter
from app.core.security import create_access_token, hash_password, hash_token, new_one_time_token, verify_password
from app.models.intel import Department
from app.models.user import District, PasswordToken, User
from app.schemas import (
    DepartmentCreate, DepartmentUpdate, IssuedToken, PasswordChange, PasswordSet, ProfileUpdate, ProvisionOut, Token,
    UserCreate, UserOut, UserUpdate, VerifyIn,
)
from app.services import audit, usage

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1")

ACTIVATION_HOURS = 72
RESET_HOURS = 2
system_admin = require_permission(Perm.SYSTEM_ADMIN)
_DUMMY_HASH = hash_password("not-a-real-password-for-timing")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)  # SQLite returns naive datetimes


def _fail(request: Request, db: Session, email: str, reason: str, pair: str, ip_key: str, window: int, user: User | None = None) -> None:
    login_limiter.fail(pair, window)
    login_limiter.fail(ip_key, window)
    audit.record(db, "auth.login_failed", user.id if user else None, ip=client_ip(request),
                 details={"email": email[:255], "reason": reason})
    db.commit()
    usage.record(db, "login", None, False, 0)


@router.post("/auth/login", response_model=Token, tags=["auth"])
def login(request: Request, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    s = get_settings()
    ip = client_ip(request) or "unknown"
    email = form.username.lower()[:255]
    pair, ip_key, window = f"{ip}|{email}", f"ip:{ip}", s.login_window_seconds
    wait = max(login_limiter.retry_after(pair, s.login_max_failures, window),
               login_limiter.retry_after(ip_key, s.login_ip_max_failures, window))
    if wait:  # checked before the password so a correct guess during lockout is also refused
        log.warning("login throttled ip=%s", ip)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts. Try again later.",
                            {"Retry-After": str(wait)})
    user = db.scalar(select(User).where(User.email == email))
    password_ok = verify_password(form.password, user.hashed_password if user else _DUMMY_HASH)
    if not user or not password_ok:
        _fail(request, db, form.username, "bad_credentials", pair, ip_key, window, user)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    if not user.is_active:
        _fail(request, db, form.username, "suspended", pair, ip_key, window, user)
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account is suspended. Contact your administrator.")
    if user.verified_at is None:
        _fail(request, db, form.username, "unverified", pair, ip_key, window, user)
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account is awaiting verification by an administrator.")
    login_limiter.reset(pair)
    user.last_login_at = _now()
    audit.record(db, "auth.login", user.id, "user", user.id, client_ip(request))
    db.commit()
    usage.record(db, "login", user.id, True, 0)
    return Token(access_token=create_access_token(user.id, user.role.value, user.token_version))


@router.post("/auth/logout", status_code=204, tags=["auth"])
def logout(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Ends every session of this user (the token version is bumped), so a stolen token stops working too."""
    user.token_version += 1
    audit.record(db, "auth.logout", user.id, "user", user.id, client_ip(request))
    db.commit()


@router.get("/auth/me", response_model=UserOut, tags=["auth"])
def me(user: User = Depends(get_current_user)):
    return user


@router.patch("/auth/me", response_model=UserOut, tags=["auth"])
def update_me(body: ProfileUpdate, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.full_name.strip() != user.full_name:
        audit.record(db, "user.profile_update", user.id, "user", user.id, client_ip(request),
                     {"full_name": {"from": user.full_name, "to": body.full_name.strip()}})
        user.full_name = body.full_name.strip()
        db.commit()
    return user


@router.post("/auth/change-password", response_model=Token, tags=["auth"])
def change_password(body: PasswordChange, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_settings()
    key = f"pw:{user.id}"
    wait = login_limiter.retry_after(key, s.login_max_failures, s.login_window_seconds)
    if wait:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts. Try again later.", {"Retry-After": str(wait)})
    if not verify_password(body.current_password, user.hashed_password):
        login_limiter.fail(key, s.login_window_seconds)
        audit.record(db, "auth.password_change_failed", user.id, "user", user.id, client_ip(request))
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    problem = check_password(body.new_password, user.email)
    if problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, problem)
    if body.new_password == body.current_password:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose a password different from the current one")
    login_limiter.reset(key)
    user.hashed_password, user.password_changed_at = hash_password(body.new_password), _now()
    user.token_version += 1  # every other session ends; this one continues with the returned token
    audit.record(db, "auth.password_change", user.id, "user", user.id, client_ip(request))
    db.commit()
    return Token(access_token=create_access_token(user.id, user.role.value, user.token_version))


@router.post("/auth/set-password", status_code=204, tags=["auth"])
def set_password(body: PasswordSet, request: Request, db: Session = Depends(get_db)):
    """Public endpoint: redeems a one-time activation or reset token. Every failure looks the same to the caller."""
    s = get_settings()
    ip_key = f"tok:{client_ip(request) or 'unknown'}"
    wait = login_limiter.retry_after(ip_key, s.login_max_failures, s.login_window_seconds)
    if wait:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again later.", {"Retry-After": str(wait)})
    invalid = HTTPException(status.HTTP_400_BAD_REQUEST, "This link is invalid, expired or already used")
    rec = db.scalar(select(PasswordToken).where(PasswordToken.token_hash == hash_token(body.token)))
    if rec is None or rec.used_at is not None or _aware(rec.expires_at) < _now():
        login_limiter.fail(ip_key, s.login_window_seconds)
        audit.record(db, "auth.password_set_failed", None, ip=client_ip(request))
        db.commit()
        raise invalid
    user = db.get(User, rec.user_id)
    problem = check_password(body.new_password, user.email)
    if problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, problem)
    now = _now()
    user.hashed_password, user.password_changed_at = hash_password(body.new_password), now
    user.token_version += 1
    for other in db.scalars(select(PasswordToken).where(PasswordToken.user_id == user.id, PasswordToken.used_at.is_(None))):
        other.used_at = now
    audit.record(db, "auth.password_set", user.id, "user", user.id, client_ip(request), {"purpose": rec.purpose})
    db.commit()


def _manages_any(actor: User) -> bool:
    return actor.can(Perm.USERS_MANAGE)


def _scope_ok(actor: User, target: User) -> bool:
    if _manages_any(actor):
        return True
    return (actor.can(Perm.USERS_MANAGE_DEPARTMENT) and actor.department_id is not None
            and target.department_id == actor.department_id and target.role in DEPARTMENT_ASSIGNABLE)


def _manager(actor: User = Depends(get_current_user)) -> User:
    if not (actor.can(Perm.USERS_MANAGE) or actor.can(Perm.USERS_MANAGE_DEPARTMENT)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role is not permitted to do this")
    return actor


def _target(db: Session, actor: User, user_id: int) -> User:
    u = db.get(User, user_id)
    if u is None or not _scope_ok(actor, u):  # 404, not 403: other departments' accounts are not revealed
        raise HTTPException(404, "User not found")
    return u


def _check_refs(db: Session, district_id: int | None, department_id: int | None) -> None:
    if district_id is not None and db.get(District, district_id) is None:
        raise HTTPException(422, "Unknown district_id")
    if department_id is not None:
        dep = db.get(Department, department_id)
        if dep is None or not dep.is_active:
            raise HTTPException(422, "Unknown or inactive department_id")


def _issue_token(db: Session, user: User, purpose: str, hours: int, issuer: User) -> tuple[str, PasswordToken]:
    now = _now()
    for old in db.scalars(select(PasswordToken).where(PasswordToken.user_id == user.id, PasswordToken.used_at.is_(None))):
        old.used_at = now
    token, digest = new_one_time_token()
    rec = PasswordToken(user_id=user.id, token_hash=digest, purpose=purpose, issued_by=issuer.id,
                        expires_at=now + timedelta(hours=hours))
    db.add(rec)
    return token, rec


@router.get("/users", response_model=list[UserOut], tags=["users"])
def list_users(actor: User = Depends(_manager), db: Session = Depends(get_db)):
    q = select(User).order_by(User.id)
    if not _manages_any(actor):
        q = q.where(User.department_id == actor.department_id, User.role.in_(list(DEPARTMENT_ASSIGNABLE)))
    return db.scalars(q).all()


@router.post("/users", response_model=ProvisionOut, status_code=201, tags=["users"])
def create_user(body: UserCreate, request: Request, actor: User = Depends(_manager), db: Session = Depends(get_db)):
    if not _manages_any(actor):
        if body.role not in DEPARTMENT_ASSIGNABLE:
            raise HTTPException(403, "Only a Super Administrator can create administrator accounts")
        if actor.department_id is None or body.department_id != actor.department_id:
            raise HTTPException(403, "You can only create accounts in your own department")
    _check_refs(db, body.district_id, body.department_id)
    u = User(email=body.email.lower(), full_name=body.full_name.strip(), hashed_password=hash_password(new_one_time_token()[0]),
             role=body.role, district_id=body.district_id, department_id=body.department_id, created_by=actor.id)
    db.add(u)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Email already registered")
    token, rec = _issue_token(db, u, "activate", ACTIVATION_HOURS, actor)
    audit.record(db, "user.create", actor.id, "user", u.id, client_ip(request),
                 {"email": u.email, "role": u.role.value, "department_id": u.department_id, "district_id": u.district_id})
    db.commit()
    return ProvisionOut(user=u, activation=IssuedToken(token=token, purpose="activate", expires_at=rec.expires_at))


@router.patch("/users/{user_id}", response_model=UserOut, tags=["users"])
def update_user(user_id: int, body: UserUpdate, request: Request, actor: User = Depends(_manager), db: Session = Depends(get_db)):
    u = _target(db, actor, user_id)
    changes = body.model_dump(exclude_unset=True)
    if u.id == actor.id and (changes.get("is_active") is False or ("role" in changes and changes["role"] != actor.role)):
        raise HTTPException(400, "You cannot deactivate or demote yourself")
    if not _manages_any(actor):
        if changes.get("role", Role.OFFICIAL) not in DEPARTMENT_ASSIGNABLE:
            raise HTTPException(403, "Only a Super Administrator can grant administrator roles")
        if "department_id" in changes and changes["department_id"] != actor.department_id:
            raise HTTPException(403, "You cannot move users out of your department")
    _check_refs(db, changes.get("district_id"), changes.get("department_id"))
    if changes.get("role") not in (None, Role.SUPER_ADMIN) and (changes.get("department_id", u.department_id) is None):
        raise HTTPException(422, "department_id is required for every role except Super Administrator")
    diff = {}
    for k, v in changes.items():
        old = getattr(u, k)
        if old != v:
            diff[k] = {"from": getattr(old, "value", old), "to": getattr(v, "value", v)}
            setattr(u, k, v)
    if diff.keys() & {"role", "is_active", "department_id", "district_id"}:
        u.token_version += 1  # permissions or scope changed: existing sessions must sign in again
    audit.record(db, "user.update", actor.id, "user", u.id, client_ip(request), {"diff": diff})
    db.commit()
    return u


@router.post("/users/{user_id}/verify", response_model=UserOut, tags=["users"])
def verify_user(user_id: int, body: VerifyIn, request: Request, actor: User = Depends(_manager), db: Session = Depends(get_db)):
    """Records that an administrator checked this person's identity and government employment. Required before first sign-in."""
    if user_id == actor.id:
        raise HTTPException(403, "You cannot verify your own account")
    u = _target(db, actor, user_id)
    if u.verified_at is not None:
        raise HTTPException(409, "Account is already verified")
    u.verified_at, u.verified_by = _now(), actor.id
    audit.record(db, "user.verify", actor.id, "user", u.id, client_ip(request), {"note": body.note.strip()})
    db.commit()
    return u


@router.post("/users/{user_id}/reset-token", response_model=IssuedToken, tags=["users"])
def issue_reset_token(user_id: int, request: Request, actor: User = Depends(_manager), db: Session = Depends(get_db)):
    """Issues a one-time password-reset token (also used to re-send an expired activation link). Shown once, never stored in clear."""
    if user_id == actor.id:
        raise HTTPException(403, "Use change-password for your own account")
    u = _target(db, actor, user_id)
    purpose = "activate" if u.password_changed_at is None else "reset"
    hours = ACTIVATION_HOURS if purpose == "activate" else RESET_HOURS
    token, rec = _issue_token(db, u, purpose, hours, actor)
    audit.record(db, "auth.reset_issued", actor.id, "user", u.id, client_ip(request), {"purpose": purpose, "expires_at": rec.expires_at.isoformat()})
    db.commit()
    return IssuedToken(token=token, purpose=purpose, expires_at=rec.expires_at)


@router.post("/departments", status_code=201, tags=["departments"])
def create_department(body: DepartmentCreate, request: Request, actor: User = Depends(system_admin), db: Session = Depends(get_db)):
    d = Department(code=body.code.upper(), name=body.name.strip(), is_active=True)
    db.add(d)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Department code already exists")
    audit.record(db, "department.create", actor.id, "department", d.id, client_ip(request), {"code": d.code})
    db.commit()
    return {"id": d.id, "code": d.code, "name": d.name, "is_active": d.is_active}


@router.patch("/departments/{department_id}", tags=["departments"])
def update_department(department_id: int, body: DepartmentUpdate, request: Request,
                      actor: User = Depends(require_permission(Perm.DEPARTMENT_SETTINGS)), db: Session = Depends(get_db)):
    d = db.get(Department, department_id)
    if d is None or (not actor.can(Perm.SYSTEM_ADMIN) and d.id != actor.department_id):
        raise HTTPException(404, "Department not found")
    changes = body.model_dump(exclude_unset=True)
    if "is_active" in changes and not actor.can(Perm.SYSTEM_ADMIN):
        raise HTTPException(403, "Only a Super Administrator can activate or deactivate a department")
    diff = {}
    for k, v in changes.items():
        if getattr(d, k) != v:
            diff[k] = {"from": getattr(d, k), "to": v}
            setattr(d, k, v.strip() if isinstance(v, str) else v)
    audit.record(db, "department.update", actor.id, "department", d.id, client_ip(request), {"diff": diff})
    db.commit()
    return {"id": d.id, "code": d.code, "name": d.name, "is_active": d.is_active}
