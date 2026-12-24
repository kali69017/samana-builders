<#
.SYNOPSIS
    Run the Django test suite against PostgreSQL instead of SQLite.

.DESCRIPTION
    Production runs PostgreSQL; the test suite runs SQLite. That gap is not
    cosmetic — SQLite silently tolerates things PostgreSQL rejects, so a suite
    that is green on SQLite says very little about production:

      * SQLite ignores VARCHAR(n) limits entirely. PostgreSQL raises
        `DataError: value too long`. A public form writing an over-length
        string was a 500 in production and a pass in CI.
      * sqlite3's `cursor.execute()` returns the cursor, psycopg2's returns
        None, so `cursor.execute(...).fetchone()` works on one and raises
        `AttributeError` on the other.
      * `has_select_for_update` is False on SQLite, so Django skips the
        "select_for_update cannot be used outside of a transaction" check that
        PostgreSQL enforces. Row locking is silently a no-op in tests.
      * A failed statement inside a transaction poisons the whole transaction
        on PostgreSQL; on SQLite the next statement just works.

    This script stands up a THROWAWAY cluster using the installed PostgreSQL
    binaries, runs the suite against it, and removes it. It does not touch any
    existing PostgreSQL service, its data directory, or its configuration:
    separate data directory, separate port, loopback only.

    Requires the PostgreSQL client/server binaries (initdb, pg_ctl, psql).
    Does NOT require administrator rights.

.EXAMPLE
    .\deploy\pg_test.ps1
    .\deploy\pg_test.ps1 -TestLabels "payments","bookings"
    .\deploy\pg_test.ps1 -KeepCluster      # leave it up to poke at afterwards
#>
[CmdletBinding()]
param(
    [string]   $PgBin      = "C:\Program Files\PostgreSQL\17\bin",
    [string]   $Python     = "D:\samana\.venv312\Scripts\python.exe",
    [int]      $Port       = 55433,
    [string[]] $TestLabels = @(),
    [switch]   $KeepCluster
)

$ErrorActionPreference = 'Stop'

foreach ($exe in 'initdb.exe', 'pg_ctl.exe', 'psql.exe') {
    if (-not (Test-Path (Join-Path $PgBin $exe))) {
        throw "$exe not found in $PgBin. Pass -PgBin with your PostgreSQL bin directory."
    }
}
if (-not (Test-Path $Python)) { throw "Python not found at $Python. Pass -Python." }

$base = Join-Path ([System.IO.Path]::GetTempPath()) "samana-pgtest-$PID"
$data = Join-Path $base 'data'
$log  = Join-Path $base 'server.log'
$pw   = 'samana_test'

function Stop-Cluster {
    if (Test-Path $data) {
        & "$PgBin\pg_ctl.exe" -D $data -m immediate stop 2>&1 | Out-Null
    }
    if (-not $KeepCluster -and (Test-Path $base)) {
        Remove-Item -Recurse -Force $base -ErrorAction SilentlyContinue
    }
}

try {
    Write-Host "Creating throwaway cluster in $base ..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Force -Path $base | Out-Null
    $pwfile = Join-Path $base 'pw.txt'
    Set-Content -Path $pwfile -Value $pw -Encoding ascii -NoNewline
    # -A trust is safe here: loopback only, random temp dir, deleted on exit.
    & "$PgBin\initdb.exe" -D $data -U pgtest --pwfile=$pwfile -A trust -E UTF8 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "initdb failed ($LASTEXITCODE)" }
    Remove-Item $pwfile -Force

    Write-Host "Starting on port $Port (loopback only) ..." -ForegroundColor Cyan
    # NOTE: no -w. `pg_ctl -w start` holds the console until the server exits,
    # which makes this script appear to hang; poll the port instead.
    & "$PgBin\pg_ctl.exe" -D $data -l $log -o "-p $Port -c listen_addresses=127.0.0.1" start | Out-Null

    $ready = $false
    foreach ($i in 1..30) {
        Start-Sleep -Seconds 1
        if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
            $ready = $true; break
        }
    }
    if (-not $ready) {
        if (Test-Path $log) { Get-Content $log -Tail 20 }
        throw "Cluster did not come up on port $Port"
    }

    # SUPERUSER so the Django test runner can create and drop test_samana.
    & "$PgBin\psql.exe" -U pgtest -h 127.0.0.1 -p $Port -d postgres -w -q -c `
        "CREATE ROLE samana LOGIN PASSWORD '$pw' CREATEDB SUPERUSER;" | Out-Null

    $env:DB_ENGINE   = 'postgres'
    $env:DB_NAME     = 'samana'
    $env:DB_USER     = 'samana'
    $env:DB_PASSWORD = $pw
    $env:DB_HOST     = '127.0.0.1'
    $env:DB_PORT     = "$Port"
    # Without this SECURE_SSL_REDIRECT 301s every test-client request and the
    # suite mass-fails with hundreds of bogus errors.
    $env:DJANGO_DEBUG      = 'True'
    $env:PYTHONIOENCODING  = 'utf-8'
    Remove-Item Env:\PYTHONPATH -ErrorAction SilentlyContinue

    Write-Host "Running the suite against PostgreSQL ..." -ForegroundColor Cyan
    & $Python manage.py test --noinput @TestLabels
    $code = $LASTEXITCODE
    Write-Host "Suite exit code: $code" -ForegroundColor $(if ($code -eq 0) { 'Green' } else { 'Red' })
    exit $code
}
finally {
    Write-Host "Tearing down the cluster ..." -ForegroundColor Cyan
    Stop-Cluster
}
