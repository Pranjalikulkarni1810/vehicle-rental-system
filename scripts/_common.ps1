# Shared helpers for the Windows PowerShell scripts. Dot-sourced, not run directly.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Py = if ($env:VR_PYTHON) { $env:VR_PYTHON } else { Join-Path $Root "backend\.venv\Scripts\python.exe" }

function Wait-Healthy {
    # Wait until both containers report "healthy" (max ~3 minutes).
    for ($i = 0; $i -lt 90; $i++) {
        $m = (docker inspect -f '{{.State.Health.Status}}' vr_mysql 2>$null)
        $g = (docker inspect -f '{{.State.Health.Status}}' vr_mongo 2>$null)
        if ($m -eq "healthy" -and $g -eq "healthy") { Write-Host "Databases healthy."; return }
        Start-Sleep -Seconds 2
    }
    throw "Databases did not become healthy in time"
}

function Invoke-Checked([scriptblock]$Block) {
    # Run a native command and stop if it fails (PowerShell 5 does not do this by itself).
    & $Block
    if ($LASTEXITCODE -ne 0) { throw "Command failed with exit code $LASTEXITCODE" }
}
