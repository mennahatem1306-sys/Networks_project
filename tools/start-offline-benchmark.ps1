param([int]$Port = 8002, [string]$Python = "")
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
if (-not $Python) {
    $projectPython = Join-Path (Get-Location) '.venv/Scripts/python.exe'
    $existingPython = Join-Path (Split-Path -Parent (Get-Location)) 'bassem-venv/Scripts/python.exe'
    if (Test-Path -LiteralPath $projectPython) { $Python = $projectPython }
    elseif (Test-Path -LiteralPath $existingPython) { $Python = $existingPython }
    else { $Python = 'python' }
}
Write-Host "Offline benchmark dashboard: http://127.0.0.1:$Port"
Write-Host "Simulated responders only. No ESP32 or MQTT broker connections."
& $Python -m uvicorn gateway.benchmark.web:app --host 127.0.0.1 --port $Port
exit $LASTEXITCODE
