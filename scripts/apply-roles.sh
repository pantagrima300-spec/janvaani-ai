#!/usr/bin/env sh
# Create/refresh the restricted application role (deploy/db/roles.sql) in the bundled PostgreSQL container.
# THIS SCRIPT HAS NOT BEEN RUN (no Docker on the dev machine). The same psql invocation (-f - with PGOPTIONS) WAS run against a
# disposable PostgreSQL 16 via Podman. Run from the repo root, after migrations:  sh scripts/apply-roles.sh
# Reads APP_DB_PASSWORD from the environment or from .env.production; the value is never echoed.
set -eu
ENV_FILE="${COMPOSE_ENV_FILES:-.env.production}"
export COMPOSE_ENV_FILES="$ENV_FILE"
if [ -z "${APP_DB_PASSWORD:-}" ]; then
  APP_DB_PASSWORD="$(sed -n 's/^APP_DB_PASSWORD=//p' "$ENV_FILE" | head -n1)"
fi
[ -n "$APP_DB_PASSWORD" ] || { echo "APP_DB_PASSWORD not set" >&2; exit 1; }
docker compose exec -T -e PGOPTIONS="-c janvaani.app_password=$APP_DB_PASSWORD" db \
  psql -v ON_ERROR_STOP=1 -U janvaani_owner -d janvaani -f - < deploy/db/roles.sql
echo "restricted role applied. Verification steps: docs/DEPLOYMENT.md section 9."
