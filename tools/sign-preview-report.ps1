# Read saved-preview aggregate JSON and sign its runner statistics.
# This is NOT a live retailer sync or a Home Assistant import acknowledgment.
param(
    [Parameter(Mandatory=$true)][ValidatePattern('^[0-9a-f]{32}$')][string]$AccountKey,
    [Parameter(Mandatory=$true)][string]$PreviewJson
)
$ErrorActionPreference = "Stop"
$item = Get-Item -LiteralPath $PreviewJson
if ($item.PSIsContainer -or $item.Length -gt 65536) { throw "Expected bounded aggregate JSON file" }
$doc = Get-Content -LiteralPath $item.FullName -Raw | ConvertFrom-Json
if ($doc.note -ne "Saved exporter snapshot only; not proof of current retailer history." -or $null -eq $doc.runner) { throw "Expected saved snapshot preview summary, not replay or raw receipts" }
$r = $doc.runner
foreach ($name in @("discovered","accepted","unchanged","failed")) {
    $v = $r.$name
    if (($v -isnot [int] -and $v -isnot [long]) -or $v -lt 0 -or $v -gt 1000000) { throw "Invalid runner count: $name" }
}
if ($r.outcome -notin @("complete","partial","reconnect_required","transient_error","unsupported")) { throw "Invalid outcome" }
& (Join-Path $PSScriptRoot "exporter-pairing.ps1") -Action Report -AccountKey $AccountKey -Outcome $r.outcome -Discovered $r.discovered -Accepted $r.accepted -Unchanged $r.unchanged -Failed $r.failed
