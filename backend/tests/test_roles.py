"""Attacks on the audit log as the restricted application role (deploy/db/roles.sql).

Needs TEST_DATABASE_URL (owner) and TEST_APP_DATABASE_URL (restricted role) on a disposable local *_test PostgreSQL.
Skipped otherwise. conftest.py applies roles.sql to the test database before any test runs.
"""
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.skipif(not os.environ.get("TEST_APP_DATABASE_URL"), reason="needs TEST_APP_DATABASE_URL")


@pytest.fixture(scope="module")
def conn():
    eng = create_engine(os.environ["TEST_APP_DATABASE_URL"])
    with eng.connect() as c:
        yield c
    eng.dispose()


def _denied(conn, stmt):
    with pytest.raises(DBAPIError, match="permission denied|must be owner|append-only|permission to set parameter"):
        conn.execute(text(stmt))
    conn.rollback()


def test_runs_as_restricted_role_not_owner(conn):
    me = conn.execute(text("select current_user")).scalar()
    assert me == "janvaani_app"
    assert conn.execute(text("select rolsuper or rolcreatedb or rolcreaterole or rolbypassrls from pg_roles where rolname=current_user")).scalar() is False
    assert conn.execute(text("select pg_has_role(current_user, tableowner, 'MEMBER') from pg_tables where tablename='audit_logs'")).scalar() is False


def test_can_read_and_append_audit_log(conn):
    conn.execute(text("select count(*) from audit_logs")).scalar()
    conn.execute(text("select version_num from alembic_version")).scalar()
    conn.rollback()  # INSERT through the app path is exercised by the whole suite running as this role


@pytest.mark.parametrize("stmt", [
    "UPDATE audit_logs SET action='x'",
    "DELETE FROM audit_logs",
    "TRUNCATE audit_logs",
    "TRUNCATE audit_logs CASCADE",
    "ALTER TABLE audit_logs DISABLE TRIGGER audit_no_mutation",
    "ALTER TABLE audit_logs DISABLE TRIGGER ALL",
    "ALTER TABLE audit_logs DISABLE TRIGGER audit_no_truncate",
    "DROP TRIGGER audit_no_mutation ON audit_logs",
    "DROP TRIGGER audit_no_truncate ON audit_logs",
    "DROP FUNCTION audit_block_mutation() CASCADE",
    "DROP TABLE audit_logs CASCADE",
    "ALTER TABLE audit_logs DROP COLUMN hash",
    "ALTER TABLE audit_logs RENAME TO audit_old",
    "CREATE TRIGGER sneaky BEFORE INSERT ON audit_logs FOR EACH ROW EXECUTE FUNCTION audit_block_mutation()",
    "ALTER TABLE audit_logs OWNER TO janvaani_app",
    "ALTER TABLE audit_logs ENABLE REPLICA TRIGGER audit_no_mutation",
    "SET session_replication_role = replica",
    "CREATE TABLE evil (id int)",
    "CREATE FUNCTION evil() RETURNS int LANGUAGE sql AS 'select 1'",
    "ALTER ROLE janvaani_app SUPERUSER",
    "DELETE FROM alembic_version",
    "UPDATE alembic_version SET version_num='0001'",
])
def test_destructive_or_privilege_changing_statements_are_denied(conn, stmt):
    _denied(conn, stmt)


def test_ordinary_tables_still_writable(conn):
    # Normal data access must keep working (the full suite also runs as this role).
    conn.execute(text("select count(*) from users")).scalar()
    conn.execute(text("update app_settings set value=value where false"))
    conn.rollback()


def test_triggers_still_enabled(conn):
    rows = dict(conn.execute(text("select tgname, tgenabled from pg_trigger where tgrelid='audit_logs'::regclass and not tgisinternal")).all())
    assert rows == {"audit_no_mutation": "O", "audit_no_truncate": "O"}


def test_self_grant_gains_nothing(conn):
    """A non-owner GRANT does not raise in PostgreSQL (it only warns), so assert the privileges did not appear."""
    conn.execute(text("GRANT UPDATE, DELETE, TRUNCATE ON audit_logs TO janvaani_app"))
    conn.commit()
    for priv in ("UPDATE", "DELETE", "TRUNCATE"):
        assert conn.execute(text("select has_table_privilege('janvaani_app','audit_logs', :p)"), {"p": priv}).scalar() is False
    for priv in ("SELECT", "INSERT"):
        assert conn.execute(text("select has_table_privilege('janvaani_app','audit_logs', :p)"), {"p": priv}).scalar() is True
