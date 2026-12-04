#!/usr/bin/env sh
# Logical backup of the bundled PostgreSQL container. THIS SCRIPT HAS NOT BEEN RUN (no Docker on the dev machine).
# The underlying `pg_dump -Fc` / `pg_restore` commands WERE run against a disposable PostgreSQL 16 (see docs/DEPLOYMENT.md s.8).
# Run from the repo root on the VM:  sh scripts/backup.sh [output-dir]
# The dump contains personal and audit data: store it encrypted, off the VM, with restricted access.
set -eu
umask 077
# `docker compose exec` re-reads docker-compose.yml, whose required variables come from the env file.
export COMPOSE_ENV_FILES="${COMPOSE_ENV_FILES:-.env.production}"
OUT="${1:-./backups}"
mkdir -p "$OUT"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
FILE="$OUT/janvaani-$STAMP.dump"
# Custom format (-Fc): compressed, restorable selectively. Runs as the owner role inside the container; no password on the command line.
if ! docker compose exec -T db pg_dump -U janvaani_owner -d janvaani -Fc > "$FILE"; then
  echo "pg_dump failed; removing partial file" >&2; rm -f "$FILE"; exit 1
fi
[ -s "$FILE" ] || { echo "backup is empty, removing" >&2; rm -f "$FILE"; exit 1; }
echo "wrote $FILE ($(wc -c < "$FILE") bytes). A backup is unproven until restored: docs/DEPLOYMENT.md section 8."
