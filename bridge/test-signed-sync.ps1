# Synthetic launcher tests: no retailer access, credentials or live network.
$ErrorActionPreference='Stop'
$source=Join-Path $PSScriptRoot 'schedule-walmart.ps1'
$tokens=$null; $errors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile($source,[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
foreach ($name in @('Read-SyncReport','Get-SignedReportSettings','Send-SignedSyncReport','Send-SyncHeartbeat','Complete-SyncAttempt','Enter-SyncMutex','Close-CollectorProcess')) {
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
  $fakeMutex=[pscustomobject]@{Busy=$true}
  $fakeMutex | Add-Member ScriptMethod WaitOne {
    param($timeout)
    if ($timeout -ne 0) { throw 'Overlap check must not wait' }
    return !$this.Busy
  }
  if (Enter-SyncMutex $fakeMutex) { throw 'Overlap was permitted' }
  $fakeMutex.Busy=$false
  if (!(Enter-SyncMutex $fakeMutex)) { throw 'Restart was blocked' }

  $fakeProcess=[pscustomobject]@{HasExited=$false;Killed=$false;Disposed=$false}
  $fakeProcess | Add-Member ScriptMethod Kill { $this.Killed=$true }
  $fakeProcess | Add-Member ScriptMethod WaitForExit { param($timeout) return $this.Killed -and $timeout -gt 0 }
  $fakeProcess | Add-Member ScriptMethod Dispose { $this.Disposed=$true }
  Close-CollectorProcess $fakeProcess
  if (!$fakeProcess.Killed -or !$fakeProcess.Disposed) { throw 'Interrupted collector cleanup was incomplete' }
  $global:LASTEXITCODE=0
  Write-Output 'Synthetic scheduled reporting tests passed.'
} finally {
  Remove-Item Env:SI_TEST_EXIT,Env:SHOPPING_HA_TOKEN,Env:WALMART_INVOICE_MCP_TOKEN,Env:SHOPPING_HA_URL -ErrorAction SilentlyContinue
  Remove-Item -LiteralPath $root -Recurse -Force
}
