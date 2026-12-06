# Run under the Windows account that owns the existing Shopping Intelligence credentials.
param([switch]$Install, [switch]$Apply)
$ErrorActionPreference = 'Stop'
$dir = Join-Path $env:LOCALAPPDATA 'ShoppingIntelligence'
$repo = Split-Path -Parent $PSScriptRoot
$inbox = Join-Path $dir 'CostcoInbox'
$state = Join-Path $dir 'costco-inbox.sqlite3'
$task = 'Shopping Intelligence Costco Inbox'
$config = Join-Path $dir 'credentials.xml'
if (!(Test-Path -LiteralPath $config -PathType Leaf)) { throw 'Existing Home Assistant credential configuration missing.' }
if (!(Test-Path -LiteralPath (Join-Path $repo 'connector_lab\costco_inbox.py'))) { throw 'Costco inbox module missing.' }
New-Item -ItemType Directory -Force -Path $inbox | Out-Null
if ($Install) {
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) { throw 'Task already exists; inspect it before replacing.' }
    $launcher = Join-Path $dir 'costco-inbox-hidden.vbs'
    $command = '"' + (Join-Path $PSHOME 'powershell.exe') + '" -NoProfile -File "' + $PSCommandPath + '" -Apply'
    $vbs = 'Set sh = CreateObject("WScript.Shell")' + [Environment]::NewLine + 'WScript.Quit sh.Run("' + $command.Replace('"','""') + '", 0, True)'
    Set-Content -LiteralPath $launcher -Value $vbs -Encoding Unicode
    $action = New-ScheduledTaskAction -Execute (Join-Path $env:SystemRoot 'System32\wscript.exe') -Argument ('//B //Nologo "' + $launcher + '"')
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(15) -RepetitionInterval (New-TimeSpan -Minutes 30)
    $principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 25) -StartWhenAvailable
    Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
    Write-Output 'Costco inbox task installed. Authorized Costco exports in Downloads or CostcoInbox are processed. Online collection is not automated.'
    exit 0
}
$code = 1
$log = Join-Path $dir 'costco-inbox-last.log'
$mutex = New-Object System.Threading.Mutex($false, 'Local\ShoppingIntelligenceCostcoInbox')
$locked = $false
try { $locked = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $locked = $true }
if (!$locked) { $mutex.Dispose(); exit 3 }
try {
    $py = (Get-Command py.exe -ErrorAction Stop).Source
    $arguments = @('-m','connector_lab.costco_inbox',$inbox,'--state',$state)
    $downloads = Join-Path $HOME 'Downloads'
    if (Test-Path -LiteralPath $downloads -PathType Container) { $arguments += @('--downloads', $downloads) }
    if ($Apply) {
        $cfg = Import-Clixml -LiteralPath $config
        $env:SHOPPING_HA_URL = $cfg.Url
        $env:SHOPPING_HA_TOKEN = [System.Net.NetworkCredential]::new("", $cfg.HA).Password
        $arguments += '--apply'
    }
    Push-Location $repo
    try {
        $output = @(& $py @arguments)
        $code = $LASTEXITCODE
        $output | Set-Content -LiteralPath $log -Encoding UTF8
        $output | Write-Output
    } finally { Pop-Location }
} catch {
    Set-Content -LiteralPath $log -Value 'Costco inbox launcher failed; inspect local configuration.'
    Write-Output 'Costco inbox launcher failed; inspect local configuration.'
    $code = 2
} finally {
    Remove-Item Env:SHOPPING_HA_TOKEN,Env:SHOPPING_HA_URL -ErrorAction SilentlyContinue
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
exit $code
