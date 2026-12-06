# Read-only dependency check for the existing Windows collector.
# No credentials, downloads, browser launches, scheduled tasks or network calls.
param([switch]$Json)
$ErrorActionPreference = 'Stop'
$node = Get-Command node.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
$helper = Get-Command walmart-invoice-mcp.cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
$chrome = Get-Command chrome.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
$chromeFound = [bool]$chrome
foreach ($root in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA)) {
    if ($root -and (Test-Path -LiteralPath (Join-Path $root 'Google\Chrome\Application\chrome.exe') -PathType Leaf)) { $chromeFound = $true }
}
$scriptFound = Test-Path -LiteralPath (Join-Path $HOME 'walmart-collect-sync.mjs') -PathType Leaf
$nodeSupported = $false
if ($node) {
    try {
        $version = & $node.Source --version 2>$null
        if ($LASTEXITCODE -eq 0 -and "$version" -match '^v(\d+)\.\d+\.\d+$') { $nodeSupported = [int]$Matches[1] -ge 22 }
    } catch {}
}
$result = [ordered]@{
    node = [bool]$node
    nodeSupported = $nodeSupported
    chrome = $chromeFound
    exporter = [bool]$helper
    collectorScript = [bool]$scriptFound
    interactiveSession = [Environment]::UserInteractive
}
$result['dependenciesReady'] = -not ($result.Values -contains $false)
if ($Json) { $result | ConvertTo-Json -Compress }
else {
    foreach ($key in $result.Keys) { Write-Output ("{0}: {1}" -f $key,$result[$key]) }
    Write-Output 'Dependency check only. Retailer login, pairing and synchronization have not been verified.'
}
if (!$result.dependenciesReady) { exit 1 }
exit 0
