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
$mutex = New-Object System.Threading.Mutex($false, 'Local\ShoppingIntelligenceWalmartSync')
$locked=$false
try { $locked=$mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $locked=$true }
if (!$locked) { $mutex.Dispose(); exit 3 }
$runId=[DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss-fff')
$runDir=Join-Path $dir 'runs'
New-Item -ItemType Directory -Force -Path $runDir | Out-Null
$log=Join-Path $runDir ($runId+'.log')
$errLog=Join-Path $runDir ($runId+'.error.log')
$launcherLog=Join-Path $runDir ($runId+'.launcher.log')
$code=1
function Note($message) {
  Add-Content -Path $launcherLog -Value ([DateTime]::UtcNow.ToString('o')+' '+$message)
}
try {
  Note 'Starting scheduled collection.'
  if (Get-NetTCPConnection -LocalPort 8924 -State Listen -ErrorAction SilentlyContinue) { throw 'Relay port already occupied' }
  $env:SHOPPING_HA_URL=$cfg.Url
  $env:SHOPPING_HA_TOKEN=Reveal $cfg.HA
  $env:WALMART_INVOICE_MCP_TOKEN=Reveal $cfg.Walmart
  $node=(Get-Content (Join-Path $dir 'node-path.txt') -Raw).Trim()
  if (!(Test-Path $script)) { throw 'Collection script missing' }
  $p=Start-Process -FilePath $node -ArgumentList ('"' + $script + '" --collect --changed') -RedirectStandardOutput $log -RedirectStandardError $errLog -WindowStyle Hidden -PassThru
  # Acquire and retain the process handle before polling or waiting.
  $processHandle=$p.Handle
  $deadline=[DateTime]::UtcNow.AddSeconds(30)
  $ready=$false
  while (!$p.HasExited -and [DateTime]::UtcNow -lt $deadline) {
    $listener=Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8924 -State Listen -ErrorAction SilentlyContinue
    if ($listener) {
      foreach ($l in $listener) {
        $owner=Get-CimInstance Win32_Process -Filter "ProcessId = $($l.OwningProcess)"
        if ($owner.Name -eq 'node.exe' -and $owner.CommandLine -match 'walmart-invoice-mcp') {
          $ready=$true
          break
        }
      }
    }
    if ($ready) { break }
    Start-Sleep -Milliseconds 500
    $p.Refresh()
  }
  if ($ready -and !$p.HasExited) {
    Note 'Local Walmart relay verified; opening extension dashboard.'
    try {
      Start-Process 'chrome.exe' -ArgumentList 'chrome-extension://bndkihecbbkoligeekekdgommmdllfpe/dashboard.html' -ErrorAction Stop
    } catch { Note 'Chrome wake-up launch failed; checking existing connection.' }
  } else { Note 'Relay readiness not verified; no automatic Chrome launch.' }
  $p.WaitForExit()
  $actualExitCode=$p.ExitCode
  if ($null -eq $actualExitCode) {
    Note 'Node exit code unavailable; refusing to report success.'
    $code=1
  } else {
    $code=[int]$actualExitCode
  }
  Note ("Node exit code: "+$code)
  $p.Dispose()
} catch {
  Note 'Launcher failed before completion (check relay port, script and Windows permissions).'
  $code=1
} finally {
  try {
    if ($code -eq 0) { $status='ok' } else { $status='failed' }
    $base=[Uri]$env:SHOPPING_HA_URL
    if ($base.Scheme -ne 'https' -or $base.UserInfo) { throw 'Invalid HTTPS endpoint' }
    $target=[Uri]::new($base,'/api/services/shopping_intelligence/record_sync')
    $body=@{retailer='walmart';status=$status} | ConvertTo-Json -Depth 4
    Invoke-RestMethod -Uri $target -Method Post -Headers @{Authorization=('Bearer '+$env:SHOPPING_HA_TOKEN)} -ContentType 'application/json' -Body $body -MaximumRedirection 0 -TimeoutSec 20 | Out-Null
    Note ('Persistent sync status delivered: '+$status)
  } catch {
    Note 'Home Assistant heartbeat delivery failed.'
    if ($code -eq 0) { $code=2 }
  }
  try {
    $summary=Join-Path $dir 'last-sync.log'
    Set-Content -Path $summary -Value ('Run ID: '+$runId)
    if (Test-Path $log) { Get-Content $log | Add-Content $summary }
    if (Test-Path $errLog) {
      Copy-Item $errLog (Join-Path $dir 'last-sync-error.log') -Force
      if ($code -ne 0) { Get-Content $errLog -Tail 20 | Add-Content $summary }
    }
    Get-Content $launcherLog | Add-Content $summary
    Note ('Final task exit code: '+$code)
    Add-Content $summary -Value ('Final task exit code: '+$code)
  } finally {
    Remove-Item Env:SHOPPING_HA_TOKEN,Env:WALMART_INVOICE_MCP_TOKEN,Env:SHOPPING_HA_URL -ErrorAction SilentlyContinue
    $mutex.ReleaseMutex()
    $mutex.Dispose()
  }
}
exit $code
