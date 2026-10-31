$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$Port = 8443

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Virtual environment is missing. Run first_run.ps1 first." -ForegroundColor Red
    exit 1
}

if (-not (Test-Path "certs\server.crt") -or -not (Test-Path "certs\server.key")) {
    Write-Host "HTTPS certificate is missing. Generate it first:" -ForegroundColor Red
    Write-Host ".\.venv\Scripts\python.exe scripts\setup_lan_https.py --server-name student-grade.local --lan-ip 10.162.236.233 --port 8443" -ForegroundColor Yellow
    exit 1
}

$listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listener) {
    Write-Host "Port $Port is already in use:" -ForegroundColor Yellow
    $listener | Select-Object LocalAddress,LocalPort,State,OwningProcess | Format-Table -AutoSize
    Write-Host "Stop the existing process or choose another port." -ForegroundColor Yellow
    exit 1
}

Write-Host "Starting Student Grade System HTTPS service..." -ForegroundColor Cyan
Write-Host "Local: https://student-grade.local:$Port" -ForegroundColor Green
Write-Host "LAN IP: https://10.162.236.233:$Port" -ForegroundColor Green
.\.venv\Scripts\python.exe app.py
