import os
import tempfile

# Must be set before the app is imported.
_dir = tempfile.mkdtemp()
_pg = os.environ.get("TEST_DATABASE_URL")  # opt-in: owner role of a disposable local PostgreSQL (runs migrations)
_pg_app = os.environ.get("TEST_APP_DATABASE_URL")  # optional: restricted role (deploy/db/roles.sql) the app itself uses


def _guard(url: str, name: str) -> None:
    # The suite drops every table first, so refuse anything that is not clearly a local throwaway database.
    from sqlalchemy.engine import make_url

    u = make_url(url)
    if not (u.drivername.startswith("postgresql") and u.host in ("localhost", "127.0.0.1", "::1")
            and (u.database or "").endswith("_test")):
        raise RuntimeError(f"{name} must be postgresql on localhost with a database name ending in '_test'")


if _pg_app and not _pg:
    raise RuntimeError("TEST_APP_DATABASE_URL needs TEST_DATABASE_URL (the owner role that runs migrations)")
if _pg:
    _guard(_pg, "TEST_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = _pg
    os.environ["DATABASE_URL"] = _pg
    if _pg_app:
        _guard(_pg_app, "TEST_APP_DATABASE_URL")
        os.environ["DATABASE_URL"] = _pg_app
else:
    os.environ["DATABASE_URL"] = f"sqlite:///{_dir}/test.db".replace("\\", "/")
    os.environ["MIGRATION_DATABASE_URL"] = ""
os.environ["ENVIRONMENT"] = "test"
os.environ["AUDIT_HMAC_KEY"] = "test-only-audit-key-" + "x" * 24  # throwaway; real keys are generated per deployment
os.environ["AUDIT_HMAC_KEYS_PREVIOUS"] = ""
os.environ["EMBEDDING_BACKEND"] = "hashing"  # deterministic, no model download in tests

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.db import SessionLocal  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.main import app  # noqa: E402
from app.models.user import Role, User  # noqa: E402

PW = "correct-horse-battery"


def owner_session():
    """Session as the schema owner (PostgreSQL) or the only role (SQLite). Used by tamper tests that simulate a DB admin."""
    if _pg:
        from sqlalchemy.orm import Session

        from app.core.db import make_engine

        return Session(make_engine(_pg))
    return SessionLocal()


def apply_roles(owner_db, app_password: str) -> None:
    """Run deploy/db/roles.sql (the exact file operators run) as the owner."""
    from pathlib import Path

    sql = (Path(__file__).resolve().parents[2] / "deploy" / "db" / "roles.sql").read_text(encoding="utf-8")
    raw = owner_db.connection().connection.driver_connection
    with raw.cursor() as cur:
        cur.execute("SELECT set_config('janvaani.app_password', %s, false)", (app_password,))
        cur.execute(sql)
    owner_db.commit()


def disable_audit_guard(db) -> None:
    """Simulate a DB admin bypassing the append-only trigger (tamper tests only). Dialect-aware."""
    from sqlalchemy import text

    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER audit_no_mutation"))
    else:
        db.execute(text("DROP TRIGGER audit_no_update"))


def enable_audit_guard(db) -> None:
    from sqlalchemy import text

    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER audit_no_mutation"))
    else:
        from app.models.audit import immutability_ddl

        db.execute(text(immutability_ddl("sqlite")[0]))


@pytest.fixture(scope="session", autouse=True)
def migrated():
    # Tests run against the real migration, not metadata.create_all.
    cfg = Config("alembic.ini")
    if _pg:  # start from an empty schema (guarded above: local *_test database only)
        command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    if _pg_app:
        from sqlalchemy.engine import make_url

        with owner_session() as odb:
            apply_roles(odb, make_url(_pg_app).password)


@pytest.fixture(scope="session")
def client():
    return TestClient(app)


def make_user(email: str, role: Role, *, verified: bool = True, active: bool = True, department: str | None = "IPRD",
              district_id: int | None = None) -> User:
    """Create an account directly in the database (the API cannot create verified accounts without a second person)."""
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.models.intel import Department

    with SessionLocal() as db:
        dep = db.scalar(select(Department).where(Department.code == department)) if department else None
        u = User(email=email, full_name=email, hashed_password=hash_password(PW), role=role, is_active=active,
                 department_id=dep.id if dep and role != Role.SUPER_ADMIN else None, district_id=district_id,
                 verified_at=datetime.now(timezone.utc) if verified else None, password_changed_at=datetime.now(timezone.utc))
        db.add(u)
        db.commit()
        db.refresh(u)
        return u


def _make(email: str, role: Role) -> str:
    make_user(email, role)
    return email


@pytest.fixture(scope="session")
def tokens(client):
    out = {}
    for role in Role:
        email = _make(f"{role.value}@test.in", role)
        r = client.post("/api/v1/auth/login", data={"username": email, "password": PW})
        assert r.status_code == 200, r.text
        out[role] = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return out
