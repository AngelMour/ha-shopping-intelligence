# Store a dedicated MQTT password with Windows DPAPI, separate from pairing.
param(
    [Parameter(Mandatory=$true)][ValidateSet("Store","Forget")][string]$Action,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{32}$')][string]$AccountKey
)
$ErrorActionPreference = "Stop"
if ($env:OS -ne "Windows_NT") { throw "Windows required" }
$folder = Join-Path $env:LOCALAPPDATA "ShoppingIntelligence\MQTT"
$file = Join-Path $folder ($AccountKey + ".dpapi")
if ($Action -eq "Forget") {
    if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    Write-Output "Local MQTT credential removed. Revoke broker access separately."
    return
}
if (Test-Path -LiteralPath $file) { throw "Credential already exists. Forget it explicitly before replacement." }
$secret = Read-Host "Paste dedicated MQTT password (hidden)" -AsSecureString
try {
    if ($secret.Length -lt 32 -or $secret.Length -gt 128) { throw "Invalid password length" }
    New-Item -ItemType Directory -Force -Path $folder | Out-Null
    $encrypted = ConvertFrom-SecureString -SecureString $secret
    $stream = [IO.File]::Open($file,[IO.FileMode]::CreateNew)
    try {
        $bytes = [Text.Encoding]::ASCII.GetBytes($encrypted)
        $stream.Write($bytes,0,$bytes.Length)
    } finally { $stream.Dispose() }
    Write-Output "Dedicated MQTT credential stored for this Windows user."
} finally { $secret.Dispose() }
