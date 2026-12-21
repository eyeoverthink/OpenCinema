param([switch]$Dev, [int]$Port = 8000)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path "$PSScriptRoot\frontend\dist\index.html") -and -not $Dev) {
  Write-Host "Building React frontend..." -ForegroundColor Cyan
  Push-Location "$PSScriptRoot\frontend"
  npm run build
  Pop-Location
}

if ($Dev) {
  Write-Host "Starting OpenCinema API (:$Port) + Vite Dev Server (:5173)..." -ForegroundColor Cyan
  Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$PSScriptRoot\frontend'; npm run dev"
  Start-Job -ScriptBlock { Start-Sleep -Seconds 3; Start-Process "http://127.0.0.1:5173" } | Out-Null
} else {
  Write-Host "Starting OpenCinema Studio on http://127.0.0.1:$Port ..." -ForegroundColor Cyan
  Start-Job -ScriptBlock { param($p); Start-Sleep -Seconds 2; Start-Process "http://127.0.0.1:$p" } -ArgumentList $Port | Out-Null
}

python -m uvicorn backend.main:app --host 127.0.0.1 --port $Port
