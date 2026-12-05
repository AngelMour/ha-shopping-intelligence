# Synthetic launcher tests: no retailer access, credentials or live network.
$ErrorActionPreference='Stop'
$source=Join-Path $PSScriptRoot 'schedule-walmart.ps1'
$tokens=$null; $errors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile($source,[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
$fn=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Send-SignedSyncReport'},$true)
if (!$fn) { throw 'Missing report function' }
Invoke-Expression $fn.Extent.Text
$root=Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
$dir=Join-Path $root 'data'
$lab=Join-Path $root 'ShoppingIntelligenceLab'
$log=Join-Path $dir 'run.log'
$notes=[Collections.Generic.List[string]]::new()
function Note($message) { $notes.Add($message) }
function Join-Path { param($Path,$ChildPath) if ($Path -eq $HOME -and $ChildPath -eq 'ShoppingIntelligenceLab') { return $lab }; Microsoft.PowerShell.Management\Join-Path $Path $ChildPath }
try {
  New-Item -ItemType Directory -Force $dir,(Join-Path $lab '.mqtt-venv\Scripts') | Out-Null
  Send-SignedSyncReport 0
  if ($notes[-1] -notmatch 'not configured') { throw 'Opt-out failed' }
  $config=Join-Path $dir 'signed-report.json'
  @{accountVerified=$true;accountKey=('a'*32);brokerHost='localhost';brokerPort=8885} | ConvertTo-Json | Set-Content $config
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
    Send-SignedSyncReport $code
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
  Reject { Send-SignedSyncReport 1 }
  Remove-Item $log
  Reject { Send-SignedSyncReport 0 }
  Send-SignedSyncReport 1
  $env:SI_TEST_EXIT='2'
  Reject { Case complete 1 1 0 0 0 }
  $global:LASTEXITCODE=0
  Write-Output 'Synthetic scheduled reporting tests passed.'
} finally {
  Remove-Item Env:SI_TEST_EXIT,Env:SHOPPING_HA_TOKEN,Env:WALMART_INVOICE_MCP_TOKEN,Env:SHOPPING_HA_URL -ErrorAction SilentlyContinue
  Remove-Item -LiteralPath $root -Recurse -Force
}
