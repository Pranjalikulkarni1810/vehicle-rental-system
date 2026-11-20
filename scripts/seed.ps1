# Generate the synthetic dataset, train models, run the nightly job,
# build the demo scenario and print the report.  Usage: scripts\seed.ps1 [-Small]
param([switch]$Small)
. "$PSScriptRoot\_common.ps1"
Set-Location (Join-Path $Root "backend")
$size = @(); if ($Small) { $size = @("--small") }
Invoke-Checked { & $Py -m app.db.init }
Invoke-Checked { & $Py -m app.seed.generate --seed 42 @size }
Invoke-Checked { & $Py -m app.ml.train --all }
Invoke-Checked { & $Py -m app.jobs.nightly }
Invoke-Checked { & $Py -m app.seed.scenario_demo }
Invoke-Checked { & $Py -m app.seed.report }
