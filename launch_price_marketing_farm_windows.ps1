try {
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "== ULTRON V0.50 // Price Marketing Revenue Farm Launcher ==" -ForegroundColor Green

function Need-Command($name) {
  if (-not (Get-Command $name -ErrorAction SilentlyContinue)) {
    throw "Missing required command: $name"
  }
}

$pythonCmd = $null

function Test-PythonRuntime($exe, $prefixArgs = @()) {
  try {
    & $exe @prefixArgs -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" *> $null
    return ($LASTEXITCODE -eq 0)
  } catch {
    return $false
  }
}

if ((Get-Command py -ErrorAction SilentlyContinue) -and (Test-PythonRuntime "py" @("-3"))) {
  $pythonCmd = @("py","-3")
}
elseif ((Get-Command python -ErrorAction SilentlyContinue) -and (Test-PythonRuntime "python")) {
  $pythonCmd = @("python")
}
elseif ((Get-Command py -ErrorAction SilentlyContinue) -and (Test-PythonRuntime "py")) {
  $pythonCmd = @("py")
}
elseif (Get-Command py -ErrorAction SilentlyContinue) {
  Write-Host "Windows Python manager found but no usable Python runtime is installed. Installing default runtime..." -ForegroundColor Yellow
  & py install default
  if ($LASTEXITCODE -eq 0 -and (Test-PythonRuntime "py" @("-3"))) {
    $pythonCmd = @("py","-3")
  }
}

if (-not $pythonCmd) {
  throw "Python 3.10+ runtime was not found. Run ULTRON_PYTHON_WINDOWS.bat or install Python 3, then retry."
}

function Run-Python([Parameter(ValueFromRemainingArguments=$true)][string[]]$Args) {
  $exe = $pythonCmd[0]
  $prefix = @()
  if ($pythonCmd.Count -gt 1) { $prefix = $pythonCmd[1..($pythonCmd.Count-1)] }
  & $exe @prefix @Args
}

Write-Host "Running ULTRON local doctor before StarNet launch..." -ForegroundColor Green
Run-Python ultron_operator.py doctor
if ($LASTEXITCODE -ne 0) { throw "ULTRON local doctor failed. Run install_dependencies_windows.bat and retry." }

Write-Host "Creating a verified pre-launch backup when local state exists..." -ForegroundColor Green
Run-Python ultron_operator.py backup --skip-empty
if ($LASTEXITCODE -ne 0) { throw "ULTRON local-state backup failed; launch stopped to protect state." }

Need-Command "git"
Need-Command "node"
Need-Command "npm"

$defaultStarNet = Join-Path $HOME "Documents\starnet-replica"
$starNetDir = if ($env:ULTRON_STARNET_DIR) { $env:ULTRON_STARNET_DIR } else { $defaultStarNet }
Write-Host "StarNet source: $starNetDir" -ForegroundColor Green

if (-not (Test-Path $starNetDir)) {
  Write-Host "StarNet source not found. Cloning public upstream..." -ForegroundColor Yellow
  git clone https://github.com/androoAGI/starnet.git $starNetDir
  Push-Location $starNetDir
  try {
    Write-Host "Installing StarNet dependencies..." -ForegroundColor Green
    if (Test-Path "package-lock.json") { npm ci } else { npm install }
  } finally { Pop-Location }
}

# One ephemeral bearer key is inherited by both child processes and is never written to disk.
$bytes = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$key = -join ($bytes | ForEach-Object { $_.ToString("x2") })

$env:STARNET_API_KEY = $key
$env:ULTRON_MODE = "starnet"
$env:STARNET_BASE_URL = "http://127.0.0.1:8787"
$env:STARNET_ASYNC_RUNS = "1"
$env:ULTRON_AUTOMATION_CONCURRENCY = "1"
$env:STARNET_V1_MAX_CONCURRENT = "1"
# Commander planning is deterministic in local-Ollama mode so the cash queue does not
# depend on an extra StarNet LLM round-trip before worker missions begin.
$env:ULTRON_COMMANDER_DETERMINISTIC = "1"
# Pin ULTRON's five floor roles to the StarNet roster names used by the local-Ollama farm.
$env:STARNET_AGENT_ORACLE = "ORACLE"
$env:STARNET_AGENT_VECTOR = "VECTOR"
$env:STARNET_AGENT_FORGE = "FORGE"
$env:STARNET_AGENT_WATCHDOG = "WATCHDOG"
$env:STARNET_AGENT_SHIPPING = "SHIPPING"
$env:STARNET_AGENT_COMMANDER = "VECTOR"

function Test-StarNetHealth {
  try {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:8787/health" -TimeoutSec 2
    return ($null -ne $health)
  } catch {
    return $false
  }
}

function Test-StarNetBridge([string]$BearerKey) {
  try {
    $headers = @{ Authorization = "Bearer $BearerKey" }
    $models = Invoke-RestMethod -Uri "http://127.0.0.1:8787/v1/models" -Headers $headers -TimeoutSec 3
    return ($null -ne $models)
  } catch {
    return $false
  }
}

function Stop-ExistingStarNetListener {
  try {
    $listeners = Get-NetTCPConnection -LocalPort 8787 -State Listen -ErrorAction SilentlyContinue
    foreach ($listener in $listeners) {
      $pidToStop = [int]$listener.OwningProcess
      if ($pidToStop -gt 0) {
        Write-Host "Restarting existing StarNet listener on port 8787 so ULTRON and StarNet share one /v1 key..." -ForegroundColor Yellow
        Stop-Process -Id $pidToStop -Force -ErrorAction SilentlyContinue
      }
    }
    Start-Sleep -Milliseconds 800
  } catch {}
}

try {
  $linked = $false

  if (Test-StarNetHealth) {
    if (Test-StarNetBridge $key) {
      $linked = $true
      Write-Host "Reusing StarNet: health + authenticated /v1 bridge passed." -ForegroundColor Green
    } else {
      Write-Host "StarNet is healthy but its /v1 bearer key does not match this ULTRON launch." -ForegroundColor Yellow
      Stop-ExistingStarNetListener
    }
  }

  if (-not $linked) {
    Write-Host "Starting StarNet at http://127.0.0.1:8787 with the same ephemeral /v1 key ULTRON will use..." -ForegroundColor Green
    $cmd = "cd /d `"$starNetDir`" && npm start"
    $star = Start-Process -FilePath "cmd.exe" -ArgumentList "/k", $cmd -PassThru
  }

  for ($i = 0; $i -lt 90 -and -not $linked; $i++) {
    if ((Test-StarNetHealth) -and (Test-StarNetBridge $key)) {
      $linked = $true
      break
    }
    Start-Sleep -Milliseconds 500
  }

  if (-not $linked) {
    throw "StarNet did not pass BOTH /health and authenticated /v1/models with the ULTRON bridge key. ULTRON was not started because that would only produce HTTP 401 errors."
  }

  Write-Host "StarNet health + authenticated /v1 bridge passed." -ForegroundColor Green

  # The browser may still be connected to an older ULTRON runtime that inherited a previous
  # StarNet bearer key. Stop ONLY the listener on ULTRON's local port before starting this
  # runtime so both sides of the bridge share the same in-memory key.
  try {
    $ultronListeners = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
    foreach ($listener in $ultronListeners) {
      $pidToStop = [int]$listener.OwningProcess
      if ($pidToStop -gt 0) {
        Write-Host "Stopping stale ULTRON listener on port 8765 before bridge relaunch..." -ForegroundColor Yellow
        Stop-Process -Id $pidToStop -Force -ErrorAction SilentlyContinue
      }
    }
    Start-Sleep -Milliseconds 700
  } catch {}

  Start-Process "http://127.0.0.1:8765/?view=commander"
  Write-Host "Starting ULTRON V0.50 in StarNet mode. Commander Prompt will open with up to 3 concurrent pool jobs." -ForegroundColor Green
  Run-Python runtime.py
} finally {
  Remove-Item Env:STARNET_API_KEY -ErrorAction SilentlyContinue
  $key = $null
}
} catch {
  Write-Host "" 
  Write-Host "[BLOCKED] ULTRON live launcher stopped:" -ForegroundColor Red
  Write-Host $_.Exception.Message -ForegroundColor Red
  Write-Host "" 
  Write-Host "The window will stay open so the error can be read." -ForegroundColor Yellow
  Read-Host "Press Enter to close"
  exit 1
}
