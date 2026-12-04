# Create/refresh the restricted application role (deploy/db/roles.sql) in the bundled PostgreSQL container.
# THIS SCRIPT HAS NOT BEEN RUN (no Docker on the dev machine). The same psql invocation (-f - with PGOPTIONS) WAS run against a
# disposable PostgreSQL 16 via Podman. Run from the repo root, after migrations: .\scripts\apply-roles.ps1
# Reads APP_DB_PASSWORD from the environment or from .env.production; the value is never printed.
$ErrorActionPreference = "Stop"
if (-not $env:COMPOSE_ENV_FILES) { $env:COMPOSE_ENV_FILES = ".env.production" }
$pw = $env:APP_DB_PASSWORD
if (-not $pw) {
    $line = Select-String -Path $env:COMPOSE_ENV_FILES -Pattern '^APP_DB_PASSWORD=(.*)$' | Select-Object -First 1
    if ($line) { $pw = $line.Matches[0].Groups[1].Value }
}
if (-not $pw) { throw "APP_DB_PASSWORD not set" }
Get-Content -Raw deploy\db\roles.sql | docker compose exec -T -e "PGOPTIONS=-c janvaani.app_password=$pw" db psql -v ON_ERROR_STOP=1 -U janvaani_owner -d janvaani -f -
if ($LASTEXITCODE -ne 0) { throw "applying roles failed" }
"restricted role applied."
