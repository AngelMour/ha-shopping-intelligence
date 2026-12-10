# Install only the first-party collector from this local repository checkout.
param([switch]$Install)

function Install-CollectorScript {
    param([string]$Source, [string]$Destination)

    if (!(Test-Path -LiteralPath $Source -PathType Leaf)) {
        throw 'The bundled collector is missing. Keep the bridge files together.'
    }

    if (Test-Path -LiteralPath $Destination) {
        if ((Test-Path -LiteralPath $Destination -PathType Leaf) -and
            ((Get-FileHash -LiteralPath $Source).Hash -eq (Get-FileHash -LiteralPath $Destination).Hash)) {
            return 'The bundled collector is already installed.'
        }
        throw 'An existing collector was preserved. Review and back it up before replacing it.'
    }

    # Refuse to overwrite a file created after the existence check.
    [IO.File]::Copy($Source, $Destination, $false)
    return 'Installed the bundled collector script.'
}

$ErrorActionPreference = 'Stop'
$preflight = Join-Path $PSScriptRoot 'walmart-collector-preflight.ps1'
if (!(Test-Path -LiteralPath $preflight -PathType Leaf)) {
    throw 'The dependency preflight is missing. Keep the bridge files together.'
}

if ($Install) {
    $source = Join-Path $PSScriptRoot 'walmart-collect-sync.mjs'
    $destination = Join-Path $HOME 'walmart-collect-sync.mjs'
    Install-CollectorScript -Source $source -Destination $destination
} else {
    Write-Output 'Checking dependencies. Run again with -Install to copy the bundled collector.'
}

& $preflight
exit $LASTEXITCODE
