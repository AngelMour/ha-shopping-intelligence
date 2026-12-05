# Windows-only manual pairing and signed telemetry utility. No network or receipt access.
param(
    [Parameter(Mandatory=$true)][ValidateSet("Enroll","Prove","Forget","Report")][string]$Action,
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{32}$')][string]$AccountKey,
    [ValidatePattern('^[0-9a-f]{64}$')][string]$Challenge,
    [ValidateSet("complete","partial","reconnect_required","transient_error","unsupported")][string]$Outcome,
    [ValidateRange(0,1000000)][int]$Discovered,
    [ValidateRange(0,1000000)][int]$Accepted,
    [ValidateRange(0,1000000)][int]$Unchanged,
    [ValidateRange(0,1000000)][int]$Failed
)
$ErrorActionPreference = "Stop"
$folder = Join-Path $env:LOCALAPPDATA "ShoppingIntelligence\Pairing"
$file = Join-Path $folder ($AccountKey + ".dpapi")
function Convert-Hex([string]$hex) {
    $result = New-Object byte[] ($hex.Length / 2)
    for ($i=0; $i -lt $result.Length; $i++) {
        $result[$i] = [Convert]::ToByte($hex.Substring($i*2,2),16)
    }
    return ,$result
}
switch ($Action) {
    "Enroll" {
        $secret = Read-Host "Paste enrollment secret (hidden)" -AsSecureString
        $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
        try {
            $value = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
            if ($value -cnotmatch '^[0-9a-f]{64}$') { throw "Invalid secret format" }
            New-Item -ItemType Directory -Force -Path $folder | Out-Null
            $secret | ConvertFrom-SecureString | Set-Content -LiteralPath $file -Encoding ASCII
        } finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
            $secret.Dispose()
            Remove-Variable value -ErrorAction SilentlyContinue
        }
        Write-Output "Enrollment stored for this Windows user. Generate a challenge in the companion."
    }
    "Prove" {
        if (-not $Challenge) { throw "Challenge required" }
        $secret = Get-Content -LiteralPath $file -Raw | ForEach-Object { $_.Trim() } | ConvertTo-SecureString
        $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
        $key = $null
        $mac = $null
        try {
            $key = Convert-Hex ([Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr))
            $mac = New-Object System.Security.Cryptography.HMACSHA256
            $mac.Key = $key
            $message = [Text.Encoding]::UTF8.GetBytes("shopping-intelligence:v1:${AccountKey}:${Challenge}")
            [BitConverter]::ToString($mac.ComputeHash($message)).Replace("-","").ToLowerInvariant()
        } finally {
            if ($mac) { $mac.Dispose() }
            if ($key) { [Array]::Clear($key,0,$key.Length) }
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
            $secret.Dispose()
        }
    }
    "Report" {
        foreach ($name in @("Outcome","Discovered","Accepted","Unchanged","Failed")) {
            if (-not $PSBoundParameters.ContainsKey($name)) { throw "Explicit $name required" }
        }
        if (($Accepted+$Unchanged+$Failed) -gt $Discovered) { throw "Inconsistent report counts" }
        if ($Outcome -eq "complete" -and ($Failed -ne 0 -or ($Accepted+$Unchanged) -ne $Discovered)) { throw "Incomplete counts for complete outcome" }
        $secret = Get-Content -LiteralPath $file -Raw | ForEach-Object { $_.Trim() } | ConvertTo-SecureString
        $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secret)
        $key = $null
        $mac = $null
        try {
            $key = Convert-Hex ([Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr))
            $mac = New-Object System.Security.Cryptography.HMACSHA256
            $mac.Key = $key
            $now = [DateTimeOffset]::UtcNow
            $payload = [ordered]@{
                sequence = $now.ToUnixTimeMilliseconds()
                sent_at = $now.ToUnixTimeSeconds()
                outcome = $Outcome
                discovered = $Discovered
                accepted = $Accepted
                unchanged = $Unchanged
                failed = $Failed
            } | ConvertTo-Json -Compress
            $message = [Text.Encoding]::UTF8.GetBytes("shopping-intelligence:report:v1:${AccountKey}:${payload}")
            $signature = [BitConverter]::ToString($mac.ComputeHash($message)).Replace("-","").ToLowerInvariant()
            Write-Output $payload
            Write-Output $signature
        } finally {
            if ($mac) { $mac.Dispose() }
            if ($key) { [Array]::Clear($key,0,$key.Length) }
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
            $secret.Dispose()
        }
    }
    "Forget" {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
        Write-Output "Local enrollment removed. Revoke pairing separately in the companion."
    }
}
