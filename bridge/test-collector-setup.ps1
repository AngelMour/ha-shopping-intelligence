# Test installation against synthetic files in a temporary directory.
$ErrorActionPreference = 'Stop'
$tokens = $null
$errors = $null
$scriptPath = Join-Path $PSScriptRoot 'setup-walmart-collector.ps1'
$ast = [System.Management.Automation.Language.Parser]::ParseFile($scriptPath, [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
$fn = $ast.Find({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
    $node.Name -eq 'Install-CollectorScript'
}, $true)
if (!$fn) { throw 'Missing installer function' }
Invoke-Expression $fn.Extent.Text

function Assert-Refused {
    param([scriptblock]$Action, [string]$Message)
    try { & $Action | Out-Null }
    catch {
        if ($_.Exception.Message -notlike "*$Message*") { throw }
        return
    }
    throw "Expected refusal: $Message"
}

$root = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $root | Out-Null
try {
    $source = Join-Path $root 'bundled.mjs'
    $destination = Join-Path $root 'installed.mjs'

    Assert-Refused { Install-CollectorScript $source $destination } 'bundled collector is missing'
    if (Test-Path -LiteralPath $destination) { throw 'Missing source created a destination' }

    Set-Content -LiteralPath $source -Value 'bundled fixture'
    $result = Install-CollectorScript $source $destination
    if ($result -notlike 'Installed*' -or (Get-Content -LiteralPath $destination) -ne 'bundled fixture') {
        throw 'Installation did not copy the bundled file'
    }
    $result = Install-CollectorScript $source $destination
    if ($result -notlike '*already installed*') { throw 'Identical file was not recognized' }

    Set-Content -LiteralPath $destination -Value 'existing collector'
    Assert-Refused { Install-CollectorScript $source $destination } 'existing collector was preserved'
    if ((Get-Content -LiteralPath $destination) -ne 'existing collector') { throw 'Existing file changed' }

    $directory = Join-Path $root 'directory.mjs'
    New-Item -ItemType Directory -Path $directory | Out-Null
    Assert-Refused { Install-CollectorScript $source $directory } 'existing collector was preserved'
    if (!(Test-Path -LiteralPath $directory -PathType Container)) { throw 'Existing directory changed' }
} finally {
    Remove-Item -LiteralPath $root -Recurse -Force
}
Write-Output 'Synthetic collector installation tests passed.'
