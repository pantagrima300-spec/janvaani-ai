import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.permissions import Perm
from app.core.security import decode_token
from app.models.user import User
from app.services import audit

oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def get_current_user(token: str = Depends(oauth2), db: Session = Depends(get_db)) -> User:
    """The authenticated, verified and active user behind a valid token. A token stops working when the account is suspended,
    unverified, deleted, or its password changed or reset (`token_version`)."""
    err = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token", {"WWW-Authenticate": "Bearer"})
    try:
        payload = decode_token(token)
        user = db.get(User, int(payload["sub"]))
        version = int(payload["ver"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        raise err
    if user is None or not user.is_active or user.verified_at is None or user.token_version != version:
        raise err
    return user


def require_permission(perm: Perm):
    """Dependency factory. A refusal is itself written to the audit log (`auth.access_denied`)."""

    def checker(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
        if not user.can(perm):
            audit.record(db, "auth.access_denied", user.id, "permission", perm.value, client_ip(request),
                         {"method": request.method, "path": request.url.path, "role": user.role.value})
            db.commit()
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role is not permitted to do this")
        return user

    return checker
