$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$LanIp = "10.162.236.233"
$ServerName = "student-grade.local"
$Port = 8443

if (-not (Test-Path ".venv")) {
    Write-Host "[1/5] Creating virtual environment..." -ForegroundColor Cyan
    python -m venv .venv
}

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Virtual environment was not created correctly." -ForegroundColor Red
    exit 1
}

Write-Host "[2/5] Installing Python dependencies..." -ForegroundColor Cyan
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

Write-Host "[3/5] Generating LAN HTTPS certificate..." -ForegroundColor Cyan
.\.venv\Scripts\python.exe scripts\setup_lan_https.py --server-name $ServerName --lan-ip $LanIp --port $Port

Write-Host "[4/5] Running database migrations..." -ForegroundColor Cyan
.\.venv\Scripts\flask.exe --app app.py db upgrade

Write-Host "[5/5] Seeding demo data..." -ForegroundColor Cyan
.\.venv\Scripts\flask.exe --app app.py seed-demo

Write-Host ""
Write-Host "Initial setup complete." -ForegroundColor Green
Write-Host "Start server: .\start.ps1" -ForegroundColor Green
Write-Host "Install trusted CA on clients: certs\lan-ca.crt" -ForegroundColor Yellow
Write-Host "Open firewall as Administrator if needed:" -ForegroundColor Yellow
Write-Host "powershell -ExecutionPolicy Bypass -File scripts\open_https_firewall.ps1 -Port $Port" -ForegroundColor Yellow
