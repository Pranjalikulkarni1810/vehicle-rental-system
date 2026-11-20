# Rebuild the deterministic demo scenario of docs/DEMO.md (safe to run any time).
# -Rehearse: first run all 7 demo steps automatically and check them, then reset again.
param([switch]$Rehearse)
. "$PSScriptRoot\_common.ps1"
Set-Location (Join-Path $Root "backend")
if ($Rehearse) { Invoke-Checked { & $Py -m app.seed.demo_rehearsal } }
Invoke-Checked { & $Py -m app.seed.scenario_demo }
