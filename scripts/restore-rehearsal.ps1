# Rehearse a restore from a pg_dump -Fc file on a THROWAWAY database, and prove the result is trustworthy:
# restore (--no-owner --no-acl), re-apply the restricted role, check the schema is at the Alembic head, verify the audit chain
# (hashes + signatures, optionally against a recorded anchor), print row counts. Then destroy everything.
#
#   $env:AUDIT_HMAC_KEY = "<the production audit key>"      # needed to verify signed entries; never printed
#   .\scripts\restore-rehearsal.ps1 -Dump .\backups\janvaani-20260101T000000Z.dump [-Anchor "1234:<hash>"]
#
# Uses Podman or Docker (whichever is on PATH) with a local container bound to 127.0.0.1, random throwaway passwords, tmpfs data.
# It never connects to any other database. Exit code 0 only if every step passed.
param(
    [Parameter(Mandatory)][string]$Dump,
    [string]$Anchor = "",
    [string]$Python = ""
)
$ErrorActionPreference = "Stop"
# Resolved here, not in the param default: $PSScriptRoot is empty in param defaults under `powershell -File` on PS 5.1.
if (-not $Python) { $Python = Join-Path $PSScriptRoot "..\backend\.venv\Scripts\python.exe" }
$name = "janvaani-rehearsal"; $port = 55450; $db = "jv_rehearsal_test"
$engine = @("podman", "docker") | Where-Object { Get-Command $_ -ErrorAction SilentlyContinue } | Select-Object -First 1
if (-not $engine) { throw "Neither podman nor docker found on PATH." }
if (-not (Test-Path $Dump)) { throw "dump not found: $Dump" }
if (-not $env:AUDIT_HMAC_KEY) { Write-Warning "AUDIT_HMAC_KEY is not set: signed audit entries cannot be verified and the check will FAIL if the dump has any." }
function New-Secret { -join ((1..24) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) }) }
function Step($m) { Write-Host "== $m" }
function Run { & $engine @args; if ($LASTEXITCODE -ne 0) { throw "failed: $engine $($args -join ' ' )" } }

$owner = New-Secret; $app = New-Secret; $fail = $null
$backend = Resolve-Path (Join-Path $PSScriptRoot "..\backend")
$roles = Resolve-Path (Join-Path $PSScriptRoot "..\deploy\db\roles.sql")
try {
    Step "start throwaway database"
    Run run -d --rm --name $name -e "POSTGRES_PASSWORD=$owner" -e "POSTGRES_DB=$db" -e POSTGRES_USER=jv_owner --tmpfs /var/lib/postgresql/data -p "127.0.0.1:${port}:5432" docker.io/library/postgres:16-bookworm | Out-Null
    for ($i = 0; $i -lt 30; $i++) { & $engine exec $name pg_isready -U jv_owner -d $db 2>$null | Out-Null; if ($LASTEXITCODE -eq 0) { break }; Start-Sleep 1 }
    if ($LASTEXITCODE -ne 0) { throw "database did not become ready" }

    Step "restore (no owner, no ACL)"
    Run cp $Dump "${name}:/tmp/restore.dump"
    Run exec $name pg_restore -U jv_owner -d $db --no-owner --no-acl --exit-on-error /tmp/restore.dump

    Step "re-apply restricted role"
    Run cp $roles "${name}:/tmp/roles.sql"
    Run exec -e "PGOPTIONS=-c janvaani.app_password=$app" $name psql -q -v ON_ERROR_STOP=1 -U jv_owner -d $db -f /tmp/roles.sql

    $env:DATABASE_URL = "postgresql+psycopg://janvaani_app:$app@127.0.0.1:$port/$db"
    Remove-Item Env:MIGRATION_DATABASE_URL -ErrorAction SilentlyContinue
    Push-Location $backend
    try {
        Step "schema revision as the restricted role"
        $cur = & $Python -m alembic current 2>$null | Select-Object -Last 1
        Write-Host $cur
        if ($cur -notmatch "\(head\)") { throw "schema is not at the Alembic head" }

        Step "audit chain (hashes, signatures$(if ($Anchor) { ', anchor' }))"
        $args2 = @("-m", "app.cli", "audit-verify"); if ($Anchor) { $args2 += @("--anchor", $Anchor) }
        & $Python @args2
        if ($LASTEXITCODE -ne 0) { throw "audit chain verification FAILED" }
    } finally { Pop-Location; Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue }

    Step "row counts"
    & $engine exec $name psql -U jv_owner -d $db -tAc "select 'audit_logs',count(*) from audit_logs union all select 'users',count(*) from users union all select 'posts',count(*) from posts union all select 'drafts',count(*) from drafts"
    Step "RESTORE REHEARSAL PASSED"
} catch { $fail = $_ } finally {
    & $engine stop $name 2>$null | Out-Null   # --rm removes the container and its tmpfs data
}
if ($fail) { Write-Error "RESTORE REHEARSAL FAILED: $fail"; exit 1 }
