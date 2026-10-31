$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

Write-Host "HTTP development mode is disabled for this LAN setup." -ForegroundColor Yellow
Write-Host "Use HTTPS instead:" -ForegroundColor Yellow
Write-Host ".\start.ps1" -ForegroundColor Green
Write-Host ""
Write-Host "If a temporary HTTP-only debug server is required, create it intentionally and keep it local-only."
exit 1
