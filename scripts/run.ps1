# Start the API on :8000 (new window) and the web app on :5173 (this window).
. "$PSScriptRoot\_common.ps1"
Set-Location $Root
Invoke-Checked { docker compose up -d }
Wait-Healthy
$api = Start-Process -FilePath $Py -ArgumentList "-m","uvicorn","app.main:app","--port","8000" `
    -WorkingDirectory (Join-Path $Root "backend") -PassThru
try {
    Set-Location (Join-Path $Root "frontend")
    npm run dev
} finally {
    Stop-Process -Id $api.Id -ErrorAction SilentlyContinue
}
