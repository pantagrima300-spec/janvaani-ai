# Logical backup of the bundled PostgreSQL container (PowerShell twin of backup.sh).
# THIS SCRIPT HAS NOT BEEN RUN (no Docker on the dev machine). The underlying pg_dump/pg_restore commands were run against
# a disposable PostgreSQL 16 (see docs/DEPLOYMENT.md section 8). Run from the repo root: .\scripts\backup.ps1 [-OutDir .\backups]
# The dump contains personal and audit data: store it encrypted, off the machine, with restricted access.
param([string]$OutDir = ".\backups")
$ErrorActionPreference = "Stop"
# `docker compose exec` re-reads docker-compose.yml, whose required variables come from the env file.
if (-not $env:COMPOSE_ENV_FILES) { $env:COMPOSE_ENV_FILES = ".env.production" }
New-Item -ItemType Directory -Force $OutDir | Out-Null
$stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$file = Join-Path $OutDir "janvaani-$stamp.dump"
# cmd /c keeps the binary stream byte-exact (PowerShell 5.1 pipes would re-encode it).
cmd /c "docker compose exec -T db pg_dump -U janvaani_owner -d janvaani -Fc > `"$file`""
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $file) -or (Get-Item $file).Length -eq 0) {
    Remove-Item -Force -ErrorAction SilentlyContinue $file
    throw "backup failed or is empty"
}
"wrote $file ($((Get-Item $file).Length) bytes). A backup is unproven until restored: docs/DEPLOYMENT.md section 8."
