$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$CertPath = Join-Path $ProjectRoot "certs\lan-ca.crt"
$HostsPath = Join-Path $env:SystemRoot "System32\drivers\etc\hosts"
$HostsEntry = "127.0.0.1 student-grade.local"

if (-not (Test-Path -LiteralPath $CertPath)) {
    throw "CA certificate not found: $CertPath"
}

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Please run this script as Administrator."
}

$hostsContent = Get-Content -LiteralPath $HostsPath -ErrorAction Stop
if ($hostsContent -notmatch '(^|\s)student-grade\.local(\s|$)') {
    Add-Content -LiteralPath $HostsPath -Value $HostsEntry -ErrorAction Stop
    Write-Host "Added hosts entry: $HostsEntry" -ForegroundColor Green
} else {
    Write-Host "hosts entry already exists." -ForegroundColor Yellow
}

$imported = Import-Certificate -FilePath $CertPath -CertStoreLocation Cert:\LocalMachine\Root
Write-Host "Imported CA certificate to LocalMachine Root:" -ForegroundColor Green
$imported | Select-Object Subject, Thumbprint, NotAfter | Format-Table -AutoSize

ipconfig /flushdns | Out-Null
Write-Host "DNS cache flushed." -ForegroundColor Green
Write-Host "Done. Restart the browser if it still shows a certificate warning." -ForegroundColor Green
