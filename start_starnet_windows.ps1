Set-Location $PSScriptRoot
$env:ULTRON_MODE = "starnet"
$env:STARNET_ASYNC_RUNS = "1"
$env:ULTRON_AUTOMATION_CONCURRENCY = "3"

$base = Read-Host "StarNet base URL [http://127.0.0.1:8787]"
if ([string]::IsNullOrWhiteSpace($base)) { $base = "http://127.0.0.1:8787" }
$env:STARNET_BASE_URL = $base

$secure = Read-Host "StarNet /v1 bearer key (same STARNET_API_KEY used to launch StarNet; not saved)" -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
  $env:STARNET_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
  if (($env:STARNET_API_KEY).Length -lt 16) { throw "StarNet requires a bearer key of at least 16 characters." }

  Write-Host "V0.50 auto-discovers roster agents named exactly ORACLE / VECTOR / FORGE / WATCHDOG / SHIPPING (SHIPPER is also accepted)."
  Write-Host "Only enter mappings below if your StarNet agent names differ."
  $oracle = Read-Host "ORACLE StarNet agent [auto]"
  $vector = Read-Host "VECTOR StarNet agent [auto]"
  $forge = Read-Host "FORGE StarNet agent [auto]"
  $watchdog = Read-Host "WATCHDOG StarNet agent [auto]"
  $shipping = Read-Host "SHIPPING StarNet agent [auto]"
  if ($oracle) { $env:STARNET_AGENT_ORACLE = $oracle }
  if ($vector) { $env:STARNET_AGENT_VECTOR = $vector }
  if ($forge) { $env:STARNET_AGENT_FORGE = $forge }
  if ($watchdog) { $env:STARNET_AGENT_WATCHDOG = $watchdog }
  if ($shipping) { $env:STARNET_AGENT_SHIPPING = $shipping }

  Start-Process "http://127.0.0.1:8765/?view=commander"
  if (Get-Command py -ErrorAction SilentlyContinue) { py runtime.py }
  else { python runtime.py }
} finally {
  Remove-Item Env:STARNET_API_KEY -ErrorAction SilentlyContinue
}