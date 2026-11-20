# One-time setup: .env, Python venv, packages, npm packages, containers, DB objects.
. "$PSScriptRoot\_common.ps1"
Set-Location $Root
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path "backend\.venv")) { Invoke-Checked { py -3.12 -m venv backend\.venv } }
Invoke-Checked { & $Py -m pip install -q --upgrade pip }
Invoke-Checked { & $Py -m pip install -q -r backend\requirements.txt }
Push-Location frontend; Invoke-Checked { npm install --no-fund --no-audit }; Pop-Location
Invoke-Checked { docker compose up -d }
Wait-Healthy
Push-Location backend; Invoke-Checked { & $Py -m app.db.init }; Pop-Location
Write-Host "Setup complete. Next: scripts\seed.ps1  then  scripts\run.ps1"
