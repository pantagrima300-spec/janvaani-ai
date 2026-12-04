# Disposable local PostgreSQL for running the Postgres-only tests. Uses Podman or Docker, whichever is on PATH.
# The container is bound to 127.0.0.1 only, keeps its data in tmpfs (gone on stop), and uses freshly generated random
# throwaway passwords written to backend\.env.devdb (git-ignored). It never touches any other database.
#   .\scripts\dev-db.ps1 start     start the container, write backend\.env.devdb
#   .\scripts\dev-db.ps1 test      run the full backend suite as owner + restricted role against it
#   .\scripts\dev-db.ps1 stop      stop and remove the container, delete backend\.env.devdb
param([Parameter(Mandatory)][ValidateSet("start", "test", "stop")][string]$Action)
$ErrorActionPreference = "Stop"
$name = "janvaani-devdb"; $port = 55440; $db = "jv_test"
$envFile = Join-Path $PSScriptRoot "..\backend\.env.devdb"
$engine = @("podman", "docker") | Where-Object { Get-Command $_ -ErrorAction SilentlyContinue } | Select-Object -First 1
if (-not $engine) { throw "Neither podman nor docker found on PATH." }

function New-Secret { -join ((1..24) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) }) }

switch ($Action) {
    "start" {
        if (& $engine ps -a --filter "name=^$name$" --format "{{.Names}}") { throw "$name already exists; run '.\scripts\dev-db.ps1 stop' first." }
        $owner = New-Secret; $app = New-Secret
        & $engine run -d --rm --name $name -e "POSTGRES_PASSWORD=$owner" -e "POSTGRES_DB=$db" -e "POSTGRES_USER=jv_owner" `
            --tmpfs /var/lib/postgresql/data -p "127.0.0.1:${port}:5432" docker.io/library/postgres:16-bookworm | Out-Null
        for ($i = 0; $i -lt 30; $i++) { & $engine exec $name pg_isready -U jv_owner -d $db 2>$null | Out-Null; if ($LASTEXITCODE -eq 0) { break }; Start-Sleep 1 }
        if ($LASTEXITCODE -ne 0) { throw "database did not become ready" }
        @("TEST_DATABASE_URL=postgresql+psycopg://jv_owner:$owner@127.0.0.1:$port/$db",
          "TEST_APP_DATABASE_URL=postgresql+psycopg://janvaani_app:$app@127.0.0.1:$port/$db") | Set-Content -Encoding ascii $envFile
        "started $name on 127.0.0.1:$port; credentials in backend\.env.devdb (throwaway)."
    }
    "test" {
        if (-not (Test-Path $envFile)) { throw "run '.\scripts\dev-db.ps1 start' first" }
        Get-Content $envFile | ForEach-Object { $k, $v = $_ -split "=", 2; Set-Item "env:$k" $v }
        Remove-Item Env:DATABASE_URL, Env:MIGRATION_DATABASE_URL -ErrorAction SilentlyContinue
        Push-Location (Join-Path $PSScriptRoot "..\backend")
        try { & .\.venv\Scripts\python -m pytest -q } finally { Pop-Location }
    }
    "stop" {
        & $engine stop $name 2>$null | Out-Null   # --rm removes it
        Remove-Item -Force -ErrorAction SilentlyContinue $envFile
        "stopped and removed $name."
    }
}
