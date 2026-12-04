#!/usr/bin/env sh
# Linux twin of restore-rehearsal.ps1. THIS SH VERSION HAS NOT BEEN RUN (only `sh -n` syntax-checked); the PowerShell version was run.
# Restore a pg_dump -Fc file into a THROWAWAY container, re-apply the restricted role, check the Alembic head and verify the audit
# chain (hashes + signatures, optional anchor), print counts, destroy everything. Never touches any other database.
#   AUDIT_HMAC_KEY=<production audit key> sh scripts/restore-rehearsal.sh backups/janvaani-....dump [id:hash-anchor]
set -eu
DUMP="${1:?usage: restore-rehearsal.sh <dump> [anchor]}"; ANCHOR="${2:-}"
ENGINE="$(command -v podman || command -v docker || true)"; [ -n "$ENGINE" ] || { echo "need podman or docker" >&2; exit 1; }
[ -f "$DUMP" ] || { echo "dump not found" >&2; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"; PY="${PYTHON:-$HERE/../backend/.venv/bin/python}"
NAME=janvaani-rehearsal; PORT=55450; DB=jv_rehearsal_test
secret() { head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n'; }
OWNER="$(secret)"; APP="$(secret)"
cleanup() { "$ENGINE" stop "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT
"$ENGINE" run -d --rm --name "$NAME" -e POSTGRES_PASSWORD="$OWNER" -e POSTGRES_DB="$DB" -e POSTGRES_USER=jv_owner \
  --tmpfs /var/lib/postgresql/data -p "127.0.0.1:$PORT:5432" docker.io/library/postgres:16-bookworm >/dev/null
i=0; until "$ENGINE" exec "$NAME" pg_isready -U jv_owner -d "$DB" >/dev/null 2>&1; do i=$((i+1)); [ $i -lt 30 ] || { echo "db not ready" >&2; exit 1; }; sleep 1; done
echo "== restore"; "$ENGINE" cp "$DUMP" "$NAME:/tmp/restore.dump"
"$ENGINE" exec "$NAME" pg_restore -U jv_owner -d "$DB" --no-owner --no-acl --exit-on-error /tmp/restore.dump
echo "== roles"; "$ENGINE" cp "$HERE/../deploy/db/roles.sql" "$NAME:/tmp/roles.sql"
"$ENGINE" exec -e PGOPTIONS="-c janvaani.app_password=$APP" "$NAME" psql -q -v ON_ERROR_STOP=1 -U jv_owner -d "$DB" -f /tmp/roles.sql
export DATABASE_URL="postgresql+psycopg://janvaani_app:$APP@127.0.0.1:$PORT/$DB"; unset MIGRATION_DATABASE_URL || true
cd "$HERE/../backend"
echo "== revision"; "$PY" -m alembic current 2>/dev/null | tail -n1 | tee /dev/stderr | grep -q "(head)"
echo "== audit chain"; if [ -n "$ANCHOR" ]; then "$PY" -m app.cli audit-verify --anchor "$ANCHOR"; else "$PY" -m app.cli audit-verify; fi
echo "== counts"; "$ENGINE" exec "$NAME" psql -U jv_owner -d "$DB" -tAc "select 'audit_logs',count(*) from audit_logs union all select 'users',count(*) from users"
echo "== RESTORE REHEARSAL PASSED"
