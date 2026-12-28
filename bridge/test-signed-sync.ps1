# Synthetic launcher tests: no retailer access, credentials or live network.
$ErrorActionPreference='Stop'
$source=Join-Path $PSScriptRoot 'schedule-walmart.ps1'
$tokens=$null; $errors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile($source,[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
foreach ($name in @('Read-SyncReport','Get-SignedReportSettings','Send-SignedSyncReport','Send-SyncHeartbeat','Complete-SyncAttempt','Enter-SyncMutex','Close-CollectorProcess',
                    'Invoke-ScheduledSync','Invoke-SyncAttempt','Assert-RelayPortFree')) {
  $fn=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name},$true)
  if (!$fn) { throw "Missing launcher function $name" }
  Invoke-Expression $fn.Extent.Text
}
$fn=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Send-SignedSyncReport'},$true)
$root=Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
$dir=Join-Path $root 'data'
$lab=Join-Path $root 'ShoppingIntelligenceLab'
$log=Join-Path $dir 'run.log'
$notes=[Collections.Generic.List[string]]::new()
function Note($message) { $notes.Add($message) }
function Join-Path { param($Path,$ChildPath) if ($Path -eq $HOME -and $ChildPath -eq 'ShoppingIntelligenceLab') { return $lab }; Microsoft.PowerShell.Management\Join-Path $Path $ChildPath }
try {
  New-Item -ItemType Directory -Force $dir,(Join-Path $lab '.mqtt-venv\Scripts') | Out-Null
  Send-SignedSyncReport @{} $null
  if ($notes[-1] -notmatch 'not configured') { throw 'Opt-out failed' }
  $config=Join-Path $dir 'signed-report.json'
  @{accountVerified=$true;accountKey=('a'*32);brokerHost='localhost';brokerPort=8885} | ConvertTo-Json | Set-Content $config
  $settings=Get-SignedReportSettings
  @'
param($Action,$AccountKey,$Outcome,$Discovered,$Accepted,$Unchanged,$Failed)
@{outcome=$Outcome;discovered=[int]$Discovered;accepted=[int]$Accepted;unchanged=[int]$Unchanged;failed=[int]$Failed} | ConvertTo-Json -Compress
'fixture-signature'
'@ | Set-Content (Join-Path $lab 'exporter-pairing.ps1')
  # Use the installed Python executable via a wrapper path in the tested function instead of relocating its runtime.
  $python=(Get-Command python.exe).Source
  # Replace the assignment expression exactly (the original has no parentheses).
  $body=$fn.Extent.Text.Replace("Join-Path "+'$lab'+" '.mqtt-venv\Scripts\python.exe'","'$python'")
  Invoke-Expression $body
  @'
import json, sys, os
assert "--require-companion-ack" in sys.argv
assert not any(k in os.environ for k in ("SHOPPING_HA_TOKEN","WALMART_INVOICE_MCP_TOKEN","SHOPPING_HA_URL"))
lines=sys.stdin.buffer.read().decode('utf-8-sig').strip().splitlines()
assert len(lines)==2 and lines[1]=="fixture-signature"
report=json.loads(lines[0])
assert report["accepted"]+report["unchanged"]+report["failed"]<=report["discovered"]
with open(os.path.join(os.path.dirname(__file__),"observed.json"),"w") as f: json.dump(report,f)
sys.exit(int(os.environ.get("SI_TEST_EXIT","0")))
'@ | Set-Content (Join-Path $lab 'publish-report.py')
  Set-Content (Join-Path $lab 'mqtt-ca.crt') 'fixture'
  function Case($outcome,$discovered,$accepted,$unchanged,$failed,$code) {
    $r=@{outcome=$outcome;discovered=$discovered;accepted=$accepted;unchanged=$unchanged;failed=$failed}
    Set-Content $log ('SI_SYNC_REPORT '+($r | ConvertTo-Json -Compress))
    Send-SignedSyncReport (Read-SyncReport $code) $settings
    $actual=Get-Content (Join-Path $lab 'observed.json') -Raw | ConvertFrom-Json
    if ($actual.outcome -ne $outcome -or $actual.accepted -ne $accepted -or $actual.unchanged -ne $unchanged -or $actual.failed -ne $failed) { throw 'Incorrect report' }
  }
  function Reject([scriptblock]$action) { $caught=$false; try { & $action } catch { $caught=$true }; if (!$caught) { throw 'Expected refusal' } }
  $env:SHOPPING_HA_TOKEN='fixture'
  $env:WALMART_INVOICE_MCP_TOKEN='fixture'
  $env:SHOPPING_HA_URL='fixture'
  Case complete 5 2 3 0 0
  Case partial 5 1 2 1 1
  Case reconnect_required 0 0 0 0 1
  Reject { Case complete 1 2 0 0 0 }
  Reject { Case complete 1 '1' 0 0 0 }
  Set-Content $log @('SI_SYNC_REPORT {}','SI_SYNC_REPORT {}')
  Reject { Read-SyncReport 1 }
  Remove-Item $log
  Reject { Read-SyncReport 0 }
  Send-SignedSyncReport (Read-SyncReport 1) $settings
  $env:SI_TEST_EXIT='2'
  Reject { Case complete 1 1 0 0 0 }
  function Invoke-RestMethod {
    param($Uri,$Method,$Headers,$ContentType,$Body,$MaximumRedirection,$TimeoutSec)
    if ($Uri.Host -ne 'fixture.invalid') { throw 'Unexpected heartbeat endpoint' }
    $script:observedHeartbeat=($Body | ConvertFrom-Json).status
  }
  function CompleteCase($exitCode,$expected,$heartbeat,$outcome) {
    $env:SHOPPING_HA_URL='https://fixture.invalid'
    $env:SHOPPING_HA_TOKEN='fixture'
    $script:observedHeartbeat=$null
    if ((Complete-SyncAttempt $exitCode $settings) -ne $expected) { throw 'Incorrect launcher exit code' }
    if ($script:observedHeartbeat -ne $heartbeat) { throw 'Incorrect heartbeat' }
    $report=Get-Content (Join-Path $lab 'observed.json') -Raw | ConvertFrom-Json
    if ($report.outcome -ne $outcome) { throw 'Incorrect launcher report outcome' }
  }
  $env:SI_TEST_EXIT='0'
  Set-Content $log 'SI_SYNC_REPORT {"outcome":"complete","discovered":2,"accepted":1,"unchanged":0,"failed":0}'
  CompleteCase 0 1 failed transient_error
  Remove-Item $log
  CompleteCase 0 1 failed transient_error
  Set-Content $log 'SI_SYNC_REPORT {"outcome":"reconnect_required","discovered":0,"accepted":0,"unchanged":0,"failed":0}'
  CompleteCase 1 1 failed reconnect_required
  Set-Content $log 'SI_SYNC_REPORT {"outcome":"complete","discovered":2,"accepted":0,"unchanged":2,"failed":0}'
  $env:SI_TEST_EXIT='2'
  CompleteCase 0 4 ok complete
  $env:SI_TEST_EXIT='0'
  CompleteCase 0 0 ok complete

  # Run the actual launcher, including its catch/finally and summary, against
  # synthetic process, port, mutex and credential boundaries.
  $script=Join-Path $root 'collector.mjs'
  Set-Content $script 'fixture'
  Set-Content (Join-Path $dir 'node-path.txt') 'fixture-node'
  function Import-Clixml { return @{Url='https://fixture.invalid';HA='fixture';Walmart='fixture'} }
  function Reveal($value) { return $value }
  function Note($message) {
    if ($scenario -eq 'logFailure' -and $message -like 'Collection outcome:*') { throw 'Synthetic log failure' }
    Add-Content $launcherLog $message
  }
  function Test-RelayListening {
    $state.probes++
    if ($state.started -and !(Test-Path -LiteralPath $cleanupHoldPath -PathType Leaf)) {
      $state.unarmedProbe=$true
    }
    if ($scenario -eq 'preflightFailure' -or ($scenario -eq 'probeFailure' -and $state.started)) {
      throw 'Synthetic port query failure'
    }
    return $relay.listening
  }
  function Start-Sleep($Milliseconds) {
    $state.sleeps++
    if ($scenario -eq 'draining') { $relay.listening=$false }
  }
  function Get-NetTCPConnection { return @{OwningProcess=303} }
  function Get-CimInstance($ClassName,$Filter) {
    if ($scenario -eq 'unknown') { return }
    if ($Filter -eq 'ProcessId = 303') {
      return @{Name='node.exe';CommandLine='walmart-invoice-mcp';ParentProcessId=202}
    }
    if ($Filter -eq 'ProcessId = 202') {
      $parent=if ($scenario -eq 'unrelated') { 404 } else { 101 }
      return @{Name='cmd.exe';ParentProcessId=$parent}
    }
    throw 'Unexpected process query'
  }
  function Start-Process($FilePath,$ArgumentList,$RedirectStandardOutput,$RedirectStandardError,$WindowStyle,[switch]$PassThru) {
    if ($FilePath -eq 'chrome.exe') { $state.wakes++; return }
    $state.started++
    if (!(Test-Path -LiteralPath $cleanupHoldPath -PathType Leaf)) { throw 'Collector launched without a cleanup hold' }
    if ($FilePath -ne 'fixture-node' -or $ArgumentList -ne ('"'+$script+'" --collect --changed') -or
        $env:SHOPPING_SYNC_ACCOUNT -ne ('a'*32)) { throw 'Unexpected collector invocation' }
    $relay.listening=$true
    Set-Content $RedirectStandardOutput 'SI_SYNC_REPORT {"outcome":"complete","discovered":1,"accepted":0,"unchanged":1,"failed":0}'
    return $parentProcess
  }
  function LauncherCase($scenario,$expected,$started,$wakes,$killed) {
    $state=@{started=0;wakes=0;sleeps=0;probes=0;unarmedProbe=$false}
    $lock=[pscustomobject]@{Busy=($scenario -eq 'busy');Released=$false;Disposed=$false}
    $lock | Add-Member ScriptMethod WaitOne { param($timeout) return $timeout -eq 0 -and !$this.Busy }
    $lock | Add-Member ScriptMethod ReleaseMutex { $this.Released=$true }
    $lock | Add-Member ScriptMethod Dispose { $this.Disposed=$true }
    $parentProcess=[pscustomobject]@{Id=101;Handle=1;HasExited=$false;ExitCode=0;Killed=$false;Disposed=$false}
    $parentProcess | Add-Member ScriptMethod Kill {
      $this.Killed=$true
      if ($scenario -eq 'killTimeout') { $relay.listening=$false }
    }
    $parentProcess | Add-Member ScriptMethod Dispose { $this.Disposed=$true }
    $parentProcess | Add-Member ScriptMethod WaitForExit {
      param($timeout)
      if ($this.Killed) { return $timeout -eq 5000 -and $scenario -ne 'killTimeout' }
      if ($this.HasExited) { return }
      if ($timeout -ne (28 * 60 * 1000)) { throw 'Expected bounded collector wait' }
      if ($scenario -in @('interrupted','killTimeout')) { return $false }
      $this.HasExited=$true
      if ($scenario -eq 'missingExit') { $this.ExitCode=$null }
      if ($scenario -notin @('retained','draining')) { $relay.listening=$false }
      return $true
    }
    $script:observedHeartbeat=$null
    $observed=Join-Path $lab 'observed.json'
    Remove-Item $observed -ErrorAction SilentlyContinue
    try { $result=Invoke-ScheduledSync $lock } catch {
      if ($scenario -ne 'logFailure' -or $_.Exception.Message -ne 'Synthetic log failure') { throw }
      $result='threw'
    }
    if (!$lock.Disposed -or $lock.Released -eq $lock.Busy -or $env:SHOPPING_HA_TOKEN -or
        $env:WALMART_INVOICE_MCP_TOKEN -or $env:SHOPPING_HA_URL -or $env:SHOPPING_SYNC_ACCOUNT) {
      throw "Leaked launcher state in $scenario"
    }
    if ($result -ne $expected -or $state.started -ne $started -or $state.wakes -ne $wakes -or
        $parentProcess.Killed -ne $killed -or $parentProcess.Disposed -ne [bool]$started) {
      throw "Unexpected lifecycle in $scenario (result $result, starts $($state.started), wakes $($state.wakes))"
    }
    if ($scenario -in @('busy','logFailure')) {
      if ($script:observedHeartbeat -or (Test-Path $observed)) { throw "Unexpected report in $scenario" }
      return
    }
    if ($state.unarmedProbe) { throw "Hold cleared before relay shutdown verification in $scenario" }
    $summary=Get-Content (Join-Path $dir 'last-sync.log') -Raw
    $report=Get-Content $observed -Raw | ConvertFrom-Json
    if ($expected -eq 0) {
      if ($script:observedHeartbeat -ne 'ok' -or $report.outcome -ne 'complete' -or
          $summary -notmatch 'acknowledged by Companion') { throw "Missing recovery evidence in $scenario" }
    } elseif ($script:observedHeartbeat -ne 'failed' -or $report.outcome -ne 'transient_error') {
      throw "Incorrect failure evidence in $scenario"
    }
    if (($relay.listening -or $scenario -in @('probeFailure','preflightFailure')) -and $summary -notmatch 'verify the listener owner') {
      throw "Missing supervised cleanup guidance in $scenario"
    }
    if ($relay.listening -and $started -and $state.sleeps -ne 10) { throw 'Relay cleanup wait was not bounded' }
    if ($scenario -eq 'killTimeout' -and ($summary -notmatch 'Collector exit unconfirmed' -or $relay.listening -or
        !(Test-Path -LiteralPath $cleanupHoldPath))) { throw 'Unconfirmed parent exit did not retain the hold on a vacant port' }
    if ($scenario -in @('retained','probeFailure') -and $summary -notmatch 'Relay shutdown unconfirmed') {
      throw "Missing relay shutdown warning in $scenario"
    }
    if ($scenario -eq 'held' -and ($state.probes -ne 0 -or $summary -notmatch 'cleanup hold is active' -or
        $summary -notmatch 'acknowledged by Companion' -or
        $report.discovered -ne 0 -or $report.accepted -ne 0 -or $report.unchanged -ne 0 -or $report.failed -ne 0 -or
        !(Test-Path -LiteralPath $cleanupHoldPath))) { throw 'Held restart did not stop before port preflight' }
    if ($expected -eq 0 -and (Test-Path -LiteralPath $cleanupHoldPath)) { throw 'Confirmed exit did not clear the hold' }
  }
  function Assert-HeldRestartAndRecovery($cause) {
    if (!(Test-Path -LiteralPath $cleanupHoldPath -PathType Leaf)) { throw "Missing cleanup hold after $cause" }
    # The port becomes vacant without any proof of process exit. Neither a
    # fresh invocation nor acknowledgment of the failure may release the hold.
    $relay.listening=$false
    LauncherCase held 1 0 0 $false
    LauncherCase held 1 0 0 $false
    # Simulate supervised verification of collector, helper and exporter state.
    Remove-Item -LiteralPath $cleanupHoldPath
    LauncherCase recovered 0 1 1 $false
  }
  $relay=@{listening=$false}
  $cleanupHoldPath=Join-Path $dir 'collector-cleanup.hold'
  LauncherCase busy 3 0 0 $false
  LauncherCase preflightFailure 1 0 0 $false
  $relay.listening=$true
  LauncherCase occupied 1 0 0 $false
  $relay.listening=$false
  LauncherCase interrupted 1 1 1 $true
  Assert-HeldRestartAndRecovery interrupted
  foreach ($ownerCase in @('unrelated','unknown')) {
    LauncherCase $ownerCase 1 1 0 $true
    if (!$relay.listening) { throw 'Foreign listener was disturbed' }
    Assert-HeldRestartAndRecovery $ownerCase
  }
  LauncherCase killTimeout 1 1 1 $true
  Assert-HeldRestartAndRecovery killTimeout
  LauncherCase retained 1 1 1 $false
  Assert-HeldRestartAndRecovery retained
  LauncherCase probeFailure 1 1 1 $false
  Assert-HeldRestartAndRecovery probeFailure
  LauncherCase missingExit 1 1 1 $false
  LauncherCase logFailure threw 1 1 $false
  LauncherCase draining 0 1 1 $false
  $global:LASTEXITCODE=0
  Write-Output 'Synthetic scheduled reporting tests passed.'
} finally {
  Remove-Item Env:SI_TEST_EXIT,Env:SHOPPING_HA_TOKEN,Env:WALMART_INVOICE_MCP_TOKEN,Env:SHOPPING_HA_URL -ErrorAction SilentlyContinue
  Remove-Item -LiteralPath $root -Recurse -Force
}
