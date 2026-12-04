-- Restricted application role for JanVaani AI (PostgreSQL).
--
-- Purpose: the running application connects as `janvaani_app`, which is NOT the table owner. It can read and write
-- normal data, but on `audit_logs` it can only SELECT and INSERT, and it cannot run DDL, TRUNCATE, or disable or
-- drop triggers. Schema changes (Alembic) run as the owner role via MIGRATION_DATABASE_URL.
--
-- Run as the OWNER role (the one that ran `alembic upgrade head`), AFTER migrations, against one database.
-- The password is read from a session setting so it never appears in this file or in shell history:
--   Linux/macOS:  PGOPTIONS="-c janvaani.app_password=$APP_PW" psql -v ON_ERROR_STOP=1 -U <owner> -d <db> -f deploy/db/roles.sql
--   PowerShell:   $env:PGOPTIONS="-c janvaani.app_password=$appPw"; psql -v ON_ERROR_STOP=1 -U <owner> -d <db> -f deploy/db/roles.sql
-- Idempotent: safe to re-run after any migration that adds tables (default privileges also cover new tables).
-- Password must be URL-safe (it goes into DATABASE_URL). Generate it on the server; never commit it.
-- Verified only on a disposable PostgreSQL 16 (see PROJECT_STATUS.md). On a managed service (e.g. Supabase) the
-- equivalent must be reviewed against that provider's role model first; do not run it blindly on a shared database.

DO $$
DECLARE
  pw    text := current_setting('janvaani.app_password', true);
  owner text := current_user;
  db    text := current_database();
BEGIN
  IF pw IS NULL OR length(pw) < 20 THEN
    RAISE EXCEPTION 'set janvaani.app_password (at least 20 characters) before running this script';
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'janvaani_app') THEN
    EXECUTE 'ALTER ROLE janvaani_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD ' || quote_literal(pw);
  ELSE
    EXECUTE 'CREATE ROLE janvaani_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD ' || quote_literal(pw);
  END IF;

  EXECUTE 'REVOKE ALL ON DATABASE ' || quote_ident(db) || ' FROM PUBLIC';
  EXECUTE 'GRANT CONNECT ON DATABASE ' || quote_ident(db) || ' TO janvaani_app';
  EXECUTE 'REVOKE CREATE ON SCHEMA public FROM PUBLIC';
  EXECUTE 'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM janvaani_app';
  EXECUTE 'GRANT USAGE ON SCHEMA public TO janvaani_app';
  EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO janvaani_app';
  EXECUTE 'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO janvaani_app';

  -- Tables that must not be changed by the application:
  EXECUTE 'REVOKE ALL ON TABLE audit_logs FROM janvaani_app';
  EXECUTE 'GRANT SELECT, INSERT ON TABLE audit_logs TO janvaani_app';           -- append-only
  EXECUTE 'REVOKE ALL ON TABLE alembic_version FROM janvaani_app';
  EXECUTE 'GRANT SELECT ON TABLE alembic_version TO janvaani_app';              -- /ready reads it

  -- Tables/sequences created by later migrations (run by the owner) get ordinary data access automatically.
  EXECUTE 'ALTER DEFAULT PRIVILEGES FOR ROLE ' || quote_ident(owner) ||
          ' IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO janvaani_app';
  EXECUTE 'ALTER DEFAULT PRIVILEGES FOR ROLE ' || quote_ident(owner) ||
          ' IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO janvaani_app';
END
$$;
