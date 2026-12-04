from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from app.models.user import Role


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class DistrictOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str


class DistrictCreate(BaseModel):
    code: str = Field(min_length=2, max_length=16)
    name: str = Field(min_length=2, max_length=100)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str  # validated on input; never re-validate stored data on output (a stale row must not 500 /auth/me)
    full_name: str
    role: Role
    district_id: int | None
    department_id: int | None
    is_active: bool
    status: str
    permissions: list[str]
    verified_at: datetime | None
    last_login_at: datetime | None
    created_at: datetime


class UserCreate(BaseModel):
    """Account provisioning. No password is accepted: the person sets their own through a one-time activation link."""

    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    role: Role
    department_id: int | None = None
    district_id: int | None = None

    @model_validator(mode="after")
    def _department_required(self) -> "UserCreate":
        if self.role != Role.SUPER_ADMIN and self.department_id is None:
            raise ValueError("department_id is required for every role except Super Administrator")
        return self


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    role: Role | None = None
    district_id: int | None = None
    department_id: int | None = None
    is_active: bool | None = None


class ProfileUpdate(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


class PasswordSet(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=10, max_length=128)


class VerifyIn(BaseModel):
    note: str = Field(min_length=5, max_length=500)  # how identity and employment were checked; kept in the audit log


class IssuedToken(BaseModel):
    """Shown once. Deliver it to the person through a channel you trust; it cannot be retrieved again."""

    token: str
    purpose: str
    expires_at: datetime


class ProvisionOut(BaseModel):
    user: UserOut
    activation: IssuedToken


class DepartmentCreate(BaseModel):
    code: str = Field(min_length=2, max_length=16)
    name: str = Field(min_length=2, max_length=200)


class DepartmentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    is_active: bool | None = None


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ts: datetime
    user_id: int | None
    action: str
    entity_type: str | None
    entity_id: str | None
    ip_address: str | None
    details: dict | None
    hash: str


class ChainStatus(BaseModel):
    ok: bool
    first_bad_id: int | None
    reason: str | None = None
    entries: int = 0
    keyed_entries: int = 0
    legacy_entries: int = 0  # hash-chained but not keyed (written before AUDIT_HMAC_KEY existed)
    head_id: int | None = None
    head_hash: str | None = None
    anchor_status: str | None = None  # ok | missing | mismatch | null when no anchor was supplied


class AnchorOut(BaseModel):
    anchor: str | None  # "<id>:<hash>" of the newest entry; record it OUTSIDE the database
    entries: int
    generated_at: datetime
    note: str
