from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.core.permissions import Perm, Role, permissions_of

__all__ = ["District", "PasswordToken", "Role", "User", "utcnow"]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class District(Base):
    __tablename__ = "districts"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    hashed_password: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(
        Enum(Role, values_callable=lambda e: [m.value for m in e], native_enum=False, length=32, create_constraint=False))
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), nullable=True)  # NULL = state-level
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)  # False = suspended
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)  # NULL = identity not yet verified
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0)  # bumped to end every session of this user
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    district: Mapped[District | None] = relationship()

    @property
    def status(self) -> str:
        if not self.is_active:
            return "suspended"
        return "active" if self.verified_at is not None else "pending_verification"

    @property
    def permissions(self) -> list[str]:
        return sorted(p.value for p in permissions_of(self.role))

    def can(self, perm: Perm) -> bool:
        return perm in permissions_of(self.role)


class PasswordToken(Base):
    """One-time token used to activate a new account or reset a password. Only a SHA-256 of the token is stored."""

    __tablename__ = "password_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    purpose: Mapped[str] = mapped_column(String(16))  # "activate" | "reset"
    issued_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
