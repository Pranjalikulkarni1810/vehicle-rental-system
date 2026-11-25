# One-command check of the whole project (Windows). Prints a PASS/FAIL table; exit code 1 on any failure.
# Uses SEPARATE databases (vehicle_rental_verify, vehicle_rental_logs_verify) and a separate models folder,
# so your full demo data set is not touched.
#   scripts\verify_all.ps1          # everything except the browser test
#   scripts\verify_all.ps1 -E2E     # also run the Playwright test (needs: npx playwright install chromium)
param([switch]$E2E)
. "$PSScriptRoot\_common.ps1"
$ErrorActionPreference = "Continue"
Set-Location $Root
$Frontend = if ($env:VR_FRONTEND_DIR) { $env:VR_FRONTEND_DIR } else { Join-Path $Root "frontend" }
$Backend = Join-Path $Root "backend"
$env:MYSQL_DATABASE = "vehicle_rental_verify"; $env:MONGO_DATABASE = "vehicle_rental_logs_verify"
$env:MODELS_DIR = "../models/verify"; $env:SCHEDULER_ENABLED = "false"
$results = @(); $failed = $false

function Step([string]$Name, [scriptblock]$Block) {
    $log = Join-Path $Root (".verify_" + ($Name -replace "[^A-Za-z0-9]+", "_") + ".log")
    Write-Host -NoNewline ("{0,-34} ... " -f $Name)
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        & $Block *> $log
        $ok = ($LASTEXITCODE -eq 0 -or $null -eq $LASTEXITCODE)
    } catch { $ok = $false; $_ | Out-File -Append $log }
    $s = [int]$sw.Elapsed.TotalSeconds
    if ($ok) { Write-Host "PASS (${s}s)"; Remove-Item $log -ErrorAction SilentlyContinue; $script:results += "PASS  $Name" }
    else { Write-Host "FAIL (${s}s) - see $log"; $script:results += "FAIL  $Name"; $script:failed = $true }
}

function Smoke {
    $api = Start-Process -FilePath $Py -ArgumentList "-m","uvicorn","app.main:app","--port","8001" -WorkingDirectory $Backend -PassThru -WindowStyle Hidden
    try {
        for ($i = 0; $i -lt 40; $i++) { try { $h = Invoke-RestMethod "http://127.0.0.1:8001/api/health"; break } catch { Start-Sleep 1 } }
        if (-not $h.mysql) { throw "health check failed" }
        $start = (Get-Date).ToUniversalTime().AddDays(2).ToString("yyyy-MM-ddT05:00:00Z")
        $end = (Get-Date).ToUniversalTime().AddDays(3).ToString("yyyy-MM-ddT05:00:00Z")
        # try the branches in turn until one has a free car on that date (busy branches may have none)
        $found = $false
        foreach ($b in (Invoke-RestMethod "http://127.0.0.1:8001/api/branches")) {
            $body = @{ vehicle_class = "FourWheeler"; pickup_branch_id = $b.id; drop_branch_id = $b.id; start = $start; end = $end; est_km = 120 } | ConvertTo-Json
            $r = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8001/api/search" -ContentType "application/json" -Body $body
            if ($r.results.Count -ge 1) { $found = $true; break }
        }
        if (-not $found) { throw "no branch returned a priced vehicle" }
        $global:LASTEXITCODE = 0
    } finally { Stop-Process -Id $api.Id -ErrorAction SilentlyContinue }
}

function E2ETest {
    $api = Start-Process -FilePath $Py -ArgumentList "-m","uvicorn","app.main:app","--port","8000" -WorkingDirectory $Backend -PassThru -WindowStyle Hidden
    try { Start-Sleep 5; Push-Location $Frontend; npx playwright test --reporter=line } finally { Pop-Location; Stop-Process -Id $api.Id -ErrorAction SilentlyContinue }
}

Step "docker containers up"         { docker compose up -d }
Step "databases healthy"            { Wait-Healthy; $global:LASTEXITCODE = 0 }
Step "create schema (verify DB)"    { Push-Location $Backend; & $Py -m app.db.init --drop; Pop-Location }
Step "import team dataset (subset)" { Push-Location $Backend; & $Py -m app.seed.import_dataset --small; Pop-Location }
Step "train ML models"              { Push-Location $Backend; & $Py -m app.ml.train --all; Pop-Location }
Step "nightly job (7 steps)"        { Push-Location $Backend; & $Py -m app.jobs.nightly; Pop-Location }
Step "seed report sanity checks"    { Push-Location $Backend; & $Py -m app.seed.report; Pop-Location }
Step "demo scenario rehearsal"      { Push-Location $Backend; & $Py -m app.seed.demo_rehearsal; Pop-Location }
Step "backend tests (pytest)"       { Push-Location $Backend; & $Py -m pytest -q; Pop-Location }
Step "frontend unit tests (vitest)" { Push-Location $Frontend; npm run test; Pop-Location }
Step "frontend build (tsc + vite)"  { Push-Location $Frontend; npm run build; Pop-Location }
Step "API smoke: health + search"   { Smoke }
if ($E2E) { Step "browser E2E (playwright)" { E2ETest } }

Write-Host "`n================ RESULT ================"
$results | ForEach-Object { Write-Host "  $_" }
if ($failed) { Write-Host "SOME STEPS FAILED"; exit 1 } else { Write-Host "ALL PASS"; exit 0 }
