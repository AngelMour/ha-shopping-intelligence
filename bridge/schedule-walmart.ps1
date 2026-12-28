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
function Reveal([Security.SecureString]$s) {
  $p = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
  try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($p) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($p) }
}
function Enter-SyncMutex($mutex) {
  try { return $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { return $true }
}
function Note($message) {
  Add-Content -Path $launcherLog -Value ([DateTime]::UtcNow.ToString('o')+' '+$message)
}
function Read-SyncReport([int]$CollectionCode) {
  $report=@{outcome='transient_error';discovered=0;accepted=0;unchanged=0;failed=0}
  $lines=@()
  if (Test-Path -LiteralPath $log) { $lines=@(Get-Content -LiteralPath $log | Where-Object { $_.StartsWith('SI_SYNC_REPORT ') }) }
  if ($lines.Count -gt 1) { throw 'Ambiguous sync telemetry' }
  if ($lines.Count -eq 1) {
    $candidate=$lines[0].Substring(15) | ConvertFrom-Json
    if ($candidate.outcome -cnotin @('complete','partial','reconnect_required','transient_error','unsupported')) { throw 'Invalid telemetry outcome' }
    foreach ($name in @('discovered','accepted','unchanged','failed')) {
      $v=$candidate.$name
      if (($v -isnot [int] -and $v -isnot [long]) -or $v -lt 0 -or $v -gt 1000000) { throw 'Invalid telemetry count' }
      $report[$name]=[int]$v
    }
    $report.outcome=$candidate.outcome
  }
  if ($report.accepted+$report.unchanged+$report.failed -gt $report.discovered) { throw 'Inconsistent telemetry' }
  if ($report.outcome -eq 'complete' -and
      ($report.failed -ne 0 -or $report.accepted+$report.unchanged -ne $report.discovered)) {
    throw 'Complete telemetry must account for all receipts'
  }
  if (($CollectionCode -eq 0) -ne ($report.outcome -eq 'complete')) {
    throw 'Collection exit and telemetry disagree'
  }
  return $report
}
function Get-SignedReportSettings {
  $reportConfig=Join-Path $dir 'signed-report.json'
  if (!(Test-Path -LiteralPath $reportConfig)) { return }
  $settings=Get-Content -LiteralPath $reportConfig -Raw | ConvertFrom-Json
  if ($settings.accountVerified -ne $true -or $settings.accountKey -cnotmatch '^[0-9a-f]{32}$' -or !$settings.brokerHost -or $settings.brokerPort -lt 1 -or $settings.brokerPort -gt 65535) { throw 'Signed report configuration invalid or account not verified' }
  return $settings
}
function Send-SignedSyncReport($report,$settings) {
  # Presence of this local configuration is explicit opt-in after account verification.
  if (!$settings) { Note 'Signed reporting not configured; existing workflow retained.'; return }
  $lab=Join-Path $HOME 'ShoppingIntelligenceLab'
  $signer=Join-Path $lab 'exporter-pairing.ps1'
  $publisher=Join-Path $lab 'publish-report.py'
  $python=Join-Path $lab '.mqtt-venv\Scripts\python.exe'
  $ca=Join-Path $lab 'mqtt-ca.crt'
  foreach ($path in @($signer,$publisher,$python,$ca)) { if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw 'Signed reporting dependency missing' } }
  # Keep unrelated credentials out of the report publisher environment.
  Remove-Item Env:SHOPPING_HA_TOKEN,Env:WALMART_INVOICE_MCP_TOKEN,Env:SHOPPING_HA_URL,Env:SHOPPING_SYNC_ACCOUNT -ErrorAction SilentlyContinue
  $signed=@(& $signer -Action Report -AccountKey $settings.accountKey -Outcome $report.outcome -Discovered $report.discovered -Accepted $report.accepted -Unchanged $report.unchanged -Failed $report.failed)
  if ($signed.Count -ne 2) { throw 'Signer did not return a report envelope' }
  $previousEncoding=$OutputEncoding
  try {
    $OutputEncoding=New-Object System.Text.UTF8Encoding($false)
    $reply=$signed | & $python $publisher --host $settings.brokerHost --port $settings.brokerPort --ca $ca --username ("exporter_"+$settings.accountKey) --account-key $settings.accountKey --stored-password --require-companion-ack
    if ($LASTEXITCODE -ne 0) { throw 'Companion acknowledgment not confirmed' }
  } finally { $OutputEncoding=$previousEncoding }
  Note 'Signed sync report acknowledged by Companion.'
}

function Send-SyncHeartbeat([string]$status) {
  $base=[Uri]$env:SHOPPING_HA_URL
  if ($base.Scheme -ne 'https' -or $base.UserInfo) { throw 'Invalid HTTPS endpoint' }
  $target=[Uri]::new($base,'/api/services/shopping_intelligence/record_sync')
  $body=@{retailer='walmart';status=$status} | ConvertTo-Json -Depth 4
  Invoke-RestMethod -Uri $target -Method Post -Headers @{Authorization=('Bearer '+$env:SHOPPING_HA_TOKEN)} -ContentType 'application/json' -Body $body -MaximumRedirection 0 -TimeoutSec 20 | Out-Null
  Note ('Persistent sync status delivered: '+$status)
}

function Complete-SyncAttempt([int]$CollectionCode,$settings) {
  $result=$CollectionCode
  try {
    $report=Read-SyncReport $CollectionCode
  } catch {
    Note 'Collection telemetry invalid or inconsistent with process exit.'
    if ($result -eq 0) { $result=1 }
    $report=@{outcome='transient_error';discovered=0;accepted=0;unchanged=0;failed=0}
  }
  Note ('Collection outcome: '+$report.outcome)
  try {
    if ($result -eq 0) { Send-SyncHeartbeat 'ok' } else { Send-SyncHeartbeat 'failed' }
  } catch {
    Note 'Home Assistant heartbeat delivery failed.'
    if ($result -eq 0) { $result=2 }
  }
  try {
    Send-SignedSyncReport $report $settings
  } catch {
    Note 'Signed report acceptance unavailable. Check the configured broker and Companion acknowledgment before the next scheduled heartbeat.'
    if ($result -eq 0) { $result=4 }
  }
  return $result
}

function Close-CollectorProcess($process) {
  if (!$process) { return }
  try {
    if (!$process.HasExited) {
      $process.Kill()
      if (!$process.WaitForExit(5000)) { throw 'Collector did not exit after cleanup' }
    }
  } finally {
    $process.Dispose()
  }
}

function Test-RelayListening {
  # An enumeration error must not look like a vacant port.
  $network=[Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties()
  return ($network.GetActiveTcpListeners().Port -contains 8924)
}

function Assert-RelayPortFree([switch]$WaitForShutdown) {
  try {
    for ($attempt=0; $attempt -le 10; $attempt++) {
      if (!(Test-RelayListening)) { return }
      if (!$WaitForShutdown -or $attempt -eq 10) { break }
      Start-Sleep -Milliseconds 200
    }
    throw 'Relay still listening'
  } catch {
    Note 'Cannot confirm port 8924 is free. Have the operator verify the listener owner and close only a confirmed stale exporter relay. Leave unknown processes alone.'
    throw
  }
}

function Invoke-SyncAttempt {
  $runId=[DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss-fff')
  $runDir=Join-Path $dir 'runs'
  New-Item -ItemType Directory -Force -Path $runDir | Out-Null
  $log=Join-Path $runDir ($runId+'.log')
  $errLog=Join-Path $runDir ($runId+'.error.log')
  $launcherLog=Join-Path $runDir ($runId+'.launcher.log')
  $code=1
  $settings=$null
  $collectorProcess=$null
  $cleanupHold=Join-Path $dir 'collector-cleanup.hold'

  try {
    Note 'Starting scheduled collection.'
    $settings=Get-SignedReportSettings
    $cfg = Import-Clixml $config
    $env:SHOPPING_HA_URL=$cfg.Url
    $env:SHOPPING_HA_TOKEN=Reveal $cfg.HA
    $env:WALMART_INVOICE_MCP_TOKEN=Reveal $cfg.Walmart
    Remove-Item Env:SHOPPING_SYNC_ACCOUNT -ErrorAction SilentlyContinue
    if ($settings) { $env:SHOPPING_SYNC_ACCOUNT=$settings.accountKey }
    if (Test-Path -LiteralPath $cleanupHold) {
      Note 'Collector cleanup hold is active. When the task is idle, have the operator verify the collector and relay have stopped and the exporter is clean and idle before removing collector-cleanup.hold.'
      throw 'Previous cleanup unconfirmed'
    }
    Assert-RelayPortFree
    $node=(Get-Content (Join-Path $dir 'node-path.txt') -Raw).Trim()
    if (!(Test-Path $script)) { throw 'Collection script missing' }
    # Arm before launch so abrupt task termination cannot leave an untracked attempt.
    New-Item -ItemType File -Path $cleanupHold -ErrorAction Stop | Out-Null
    $collectorProcess=Start-Process -FilePath $node -ArgumentList ('"' + $script + '" --collect --changed') -RedirectStandardOutput $log -RedirectStandardError $errLog -WindowStyle Hidden -PassThru
    # Acquire and retain the process handle before polling or waiting.
    $processHandle=$collectorProcess.Handle
    $deadline=[DateTime]::UtcNow.AddSeconds(30)
    $ready=$false
    while (!$collectorProcess.HasExited -and [DateTime]::UtcNow -lt $deadline) {
      $listener=Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8924 -State Listen -ErrorAction SilentlyContinue
      if ($listener) {
        foreach ($l in $listener) {
          $owner=Get-CimInstance Win32_Process -Filter "ProcessId = $($l.OwningProcess)"
          # Only wake Chrome for this collector's cmd.exe -> Node relay.
          if ($owner.Name -ne 'node.exe' -or $owner.CommandLine -notmatch 'walmart-invoice-mcp') {
            throw 'Unknown relay owner'
          }
          $helper=Get-CimInstance Win32_Process -Filter "ProcessId = $($owner.ParentProcessId)"
          if ($helper.Name -ne 'cmd.exe' -or $helper.ParentProcessId -ne $collectorProcess.Id) {
            throw 'Unrelated relay owner'
          }
          $ready=$true
        }
      }
      if ($ready) { break }
      Start-Sleep -Milliseconds 500
      $collectorProcess.Refresh()
    }
    if ($ready -and !$collectorProcess.HasExited) {
      Note 'Local Walmart relay verified; opening extension dashboard.'
      try {
        Start-Process 'chrome.exe' -ArgumentList 'chrome-extension://bndkihecbbkoligeekekdgommmdllfpe/dashboard.html' -ErrorAction Stop
      } catch { Note 'Chrome wake-up launch failed; checking existing connection.' }
    } else { Note 'Relay readiness not verified; no automatic Chrome launch.' }
    # Leave time for cleanup and reporting inside the existing 30-minute task limit.
    if (!$collectorProcess.WaitForExit(28 * 60 * 1000)) {
      Note 'Collector timed out. Verify the exporter is idle and inspect its last job before another collection.'
      throw 'Collector timed out'
    }
    $collectorProcess.WaitForExit() # Flush redirected output after confirmed exit.
    $actualExitCode=$collectorProcess.ExitCode
    if ($null -eq $actualExitCode) {
      Note 'Node exit code unavailable; refusing to report success.'
      $code=1
    } else {
      $code=[int]$actualExitCode
    }
    Note ("Node exit code: "+$code)
  } catch {
    Note 'Launcher failed before completion (check relay port, script and Windows permissions).'
    $code=1
  } finally {
    if ($collectorProcess) {
      try {
        $cleanupFailure='Collector exit unconfirmed.'
        Close-CollectorProcess $collectorProcess
        # Keep the hold throughout shutdown. A later vacant port cannot clear it.
        $cleanupFailure='Relay shutdown unconfirmed.'
        Assert-RelayPortFree -WaitForShutdown
        $cleanupFailure='Cleanup hold removal failed.'
        Remove-Item -LiteralPath $cleanupHold -ErrorAction Stop
      } catch {
        $code=1
        Note "$cleanupFailure Leave the hold in place until an operator verifies the collector and relay have stopped and the exporter is clean and idle."
      }
    }
  }

  $code=Complete-SyncAttempt $code $settings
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
  return $code
}

function Invoke-ScheduledSync($mutex) {
  try {
    if (!(Enter-SyncMutex $mutex)) { return 3 }
    try {
      return Invoke-SyncAttempt
    } finally {
      Remove-Item Env:SHOPPING_HA_TOKEN,Env:WALMART_INVOICE_MCP_TOKEN,Env:SHOPPING_HA_URL,Env:SHOPPING_SYNC_ACCOUNT -ErrorAction SilentlyContinue
      $mutex.ReleaseMutex()
    }
  } finally {
    $mutex.Dispose()
  }
}

$mutex = New-Object System.Threading.Mutex($false, 'Local\ShoppingIntelligenceWalmartSync')
exit (Invoke-ScheduledSync $mutex)
