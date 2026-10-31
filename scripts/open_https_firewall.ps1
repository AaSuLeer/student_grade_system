param(
    [int]$Port = 8443,
    [switch]$AllowAny
)

$ErrorActionPreference = "Stop"

$RuleName = "Student Grade System HTTPS $Port"
$RemoteAddress = if ($AllowAny) { "Any" } else { "LocalSubnet" }
$Existing = Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue

if ($Existing) {
    Remove-NetFirewallRule -DisplayName $RuleName
}

New-NetFirewallRule `
    -DisplayName $RuleName `
    -Direction Inbound `
    -Action Allow `
    -Protocol TCP `
    -LocalPort $Port `
    -RemoteAddress $RemoteAddress `
    -Profile Private,Public | Out-Null

Write-Host "Firewall rule enabled for TCP $Port from $RemoteAddress."
