# Read-only dependency check for the existing Windows collector.
# No credentials, downloads, browser launches, scheduled tasks or network calls.
param([switch]$Json)
function Get-CollectorNextSteps {
    param($Checks)
    if (!$Checks.node -or !$Checks.nodeSupported) { 'Install a supported Node.js version (22 or newer).' }
    if (!$Checks.chrome) { 'Install Google Chrome for the current Windows user.' }
    if (!$Checks.exporter) { 'Install the reviewed Walmart exporter separately; automatic installation is not available.' }
    if (!$Checks.collectorScript) { 'Place the reviewed collector script in your Windows home folder.' }
    if (!$Checks.interactiveSession) { 'Run setup from your signed-in Windows desktop.' }
}
function Get-CollectorReadiness {
    param([bool]$Node,[bool]$NodeSupported,[bool]$Chrome,[bool]$Exporter,[bool]$CollectorScript,[bool]$InteractiveSession)
    $checks = [ordered]@{node=$Node;nodeSupported=$NodeSupported;chrome=$Chrome;exporter=$Exporter;collectorScript=$CollectorScript;interactiveSession=$InteractiveSession}
    $checks['dependenciesReady'] = -not ($checks.Values -contains $false)
    return $checks
}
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
$result = Get-CollectorReadiness -Node ([bool]$node) -NodeSupported $nodeSupported -Chrome $chromeFound -Exporter ([bool]$helper) -CollectorScript $scriptFound -InteractiveSession ([Environment]::UserInteractive)
$result['nextSteps'] = @(Get-CollectorNextSteps $result)
if ($Json) { $result | ConvertTo-Json -Compress }
else {
    foreach ($key in $result.Keys | Where-Object { $_ -ne 'nextSteps' }) { Write-Output ("{0}: {1}" -f $key,$result[$key]) }
    foreach ($step in $result.nextSteps) { Write-Output ('Next: ' + $step) }
    Write-Output 'Dependency check only. Retailer login, pairing and synchronization have not been verified.'
}
if (!$result.dependenciesReady) { exit 1 }
exit 0
