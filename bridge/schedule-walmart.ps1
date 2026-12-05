# Run interactively under the Windows account that owns the Chrome profile.
param([switch]$Install, [switch]$UpdateTask)
$ErrorActionPreference = 'Stop'
$dir = Join-Path $env:LOCALAPPDATA 'ShoppingIntelligence'
$config = Join-Path $dir 'credentials.xml'
$script = Join-Path $HOME 'walmart-collect-sync.mjs'
function New-HiddenSyncAction {
  $launcher=Join-Path $dir 'run-hidden.vbs'
  $ps=Join-Path $PSHOME 'powershell.exe'
  $command='"' + $ps + '" -NoProfile -File "' + $PSCommandPath + '"'
  $vbs='Set sh = CreateObject("WScript.Shell")' + [Environment]::NewLine + 'WScript.Quit sh.Run("' + $command.Replace('"','""') + '", 0, True)'
  Set-Content -Path $launcher -Value $vbs -Encoding Unicode
  New-ScheduledTaskAction -Execute (Join-Path $env:SystemRoot 'System32\wscript.exe') -Argument ('//B //Nologo "' + $launcher + '"')
}
if ($UpdateTask) {
  $task = Get-ScheduledTask -TaskName 'Shopping Intelligence Walmart Sync'
  if ($task.State -eq 'Running') { throw 'Synchronization is running; do not update the task yet.' }
  $action = New-HiddenSyncAction
  Set-ScheduledTask -TaskName 'Shopping Intelligence Walmart Sync' -Action $action | Out-Null
  Write-Output 'Existing task updated; credentials and schedule retained.'
  exit
}
if ($Install) {
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  if (!(Test-Path $script)) { throw 'Download walmart-collect-sync.mjs first.' }
  $url = Read-Host 'Home Assistant HTTPS base URL'
  $ha = Read-Host 'Home Assistant access token' -AsSecureString
  $wm = Read-Host 'Walmart MCP pairing token' -AsSecureString
  [pscustomobject]@{Url=$url;HA=$ha;Walmart=$wm} | Export-Clixml -Path $config
  $node = (Get-Command node.exe -ErrorAction Stop).Source
  Set-Content -Path (Join-Path $dir 'node-path.txt') -Value $node
  $action = New-HiddenSyncAction
  $trigger = New-ScheduledTaskTrigger -Daily -At 7pm
  $principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
  $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -StartWhenAvailable
  Register-ScheduledTask -TaskName 'Shopping Intelligence Walmart Sync' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
  Write-Output 'Daily task registered for 7 PM. Chrome and your Windows session must be available.'
  exit
}
$cfg = Import-Clixml $config
function Reveal([Security.SecureString]$s) {
  $p = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
  try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($p) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($p) }
}
$code=1
try {
  $env:SHOPPING_HA_URL=$cfg.Url
  $env:SHOPPING_HA_TOKEN=Reveal $cfg.HA
  $env:WALMART_INVOICE_MCP_TOKEN=Reveal $cfg.Walmart
  $node=(Get-Content (Join-Path $dir 'node-path.txt') -Raw).Trim()
  $log=Join-Path $dir 'last-sync.log'
  # Windows PowerShell 5.1 treats redirected native stderr as error records.
  # Use process-level redirection and check the actual Node exit code.
  $errLog=Join-Path $dir 'last-sync-error.log'
  if (!(Test-Path $script)) { throw 'Collection script missing' }
  $p=Start-Process -FilePath $node -ArgumentList ('"' + $script + '" --collect --changed') -RedirectStandardOutput $log -RedirectStandardError $errLog -WindowStyle Hidden -PassThru
  try {
    Start-Sleep -Seconds 5
    if (!$p.HasExited) {
      Start-Process 'chrome.exe' -ArgumentList 'chrome-extension://bndkihecbbkoligeekekdgommmdllfpe/dashboard.html' -ErrorAction Stop
    }
  } catch {
    Add-Content -Path $errLog -Value 'Chrome wake-up launch failed; checking existing connection.'
  }
  $p.WaitForExit()
  $p.Refresh()
  $code=$p.ExitCode
  Add-Content -Path $log -Value ("Node exit code: " + $code)
  if ($code -ne 0) {
    Get-Content $errLog -Tail 20 | Add-Content -Path $log
  }
} catch {
  Add-Content -Path (Join-Path $dir 'last-sync.log') -Value 'Synchronization launcher failed before completion.'
  $code=1
} finally {
  # Report only operational status; no receipt details or credentials.
  try {
    if ($null -ne $code -and $code -eq 0) { $status='ok' } else { $status='failed' }
    $base=[Uri]$env:SHOPPING_HA_URL
    if ($base.Scheme -ne 'https' -or $base.UserInfo) { throw 'Invalid HTTPS endpoint' }
    $target=[Uri]::new($base,'/api/services/shopping_intelligence/record_sync')
    $body=@{retailer='walmart';status=$status} | ConvertTo-Json -Depth 4
    Invoke-RestMethod -Uri $target -Method Post -Headers @{Authorization=('Bearer '+$env:SHOPPING_HA_TOKEN)} -ContentType 'application/json' -Body $body -MaximumRedirection 0 -TimeoutSec 20 | Out-Null
    Add-Content -Path (Join-Path $dir 'last-sync.log') -Value ('Persistent sync status delivered: ' + $status)
  } catch {
    Add-Content -Path (Join-Path $dir 'last-sync.log') -Value 'Home Assistant heartbeat delivery failed.'
    if ($code -eq 0) { $code=2 }
  }
  Remove-Item Env:SHOPPING_HA_TOKEN,Env:WALMART_INVOICE_MCP_TOKEN,Env:SHOPPING_HA_URL -ErrorAction SilentlyContinue
}
exit $code
