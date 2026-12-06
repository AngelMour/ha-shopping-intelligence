# Synthetic tests for readiness evaluation; no installer, credentials or network.
$ErrorActionPreference = 'Stop'
$source = Join-Path $PSScriptRoot 'walmart-collector-preflight.ps1'
$tokens=$null; $errors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile($source,[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
$fn=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Get-CollectorReadiness'},$true)
if (!$fn) { throw 'Missing readiness function' }
Invoke-Expression $fn.Extent.Text
$stepsFn=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Get-CollectorNextSteps'},$true)
if (!$stepsFn) { throw 'Missing next steps function' }
Invoke-Expression $stepsFn.Extent.Text
$names=@('Node','NodeSupported','Chrome','Exporter','CollectorScript','InteractiveSession')
for ($mask=0; $mask -lt 64; $mask++) {
    $inputs=@{}
    for ($i=0; $i -lt $names.Count; $i++) { $inputs[$names[$i]]=[bool]($mask -band (1 -shl $i)) }
    $result=Get-CollectorReadiness @inputs
    if ($result.dependenciesReady -ne ($mask -eq 63)) { throw "Incorrect readiness for mask $mask" }
    foreach ($name in $names) { if ($result[$name] -ne $inputs[$name]) { throw "Incorrect dependency result: $name" } }
    $steps=@(Get-CollectorNextSteps $result)
    $expected=0
    if (!$inputs.Node -or !$inputs.NodeSupported) { $expected++ }
    foreach ($name in @('Chrome','Exporter','CollectorScript','InteractiveSession')) { if (!$inputs[$name]) { $expected++ } }
    if ($steps.Count -ne $expected) { throw "Incorrect remediation count for mask $mask" }
    $result['nextSteps']=$steps
    $json=$result | ConvertTo-Json -Compress | ConvertFrom-Json
    if ($json.dependenciesReady -isnot [bool]) { throw 'Readiness must serialize as boolean' }
}
Write-Output 'All 64 synthetic readiness combinations passed.'
