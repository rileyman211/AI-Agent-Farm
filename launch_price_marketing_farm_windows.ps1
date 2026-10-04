$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "== ULTRON V0.50 // Price Marketing Revenue Farm Launcher ==" -ForegroundColor Green

function Need-Command($name) {
  if (-not (Get-Command $name -ErrorAction SilentlyContinue)) {
    throw "Missing required command: $name"
  }
}

$pythonCmd = $null
if (Get-Command py -ErrorAction SilentlyContinue) { $pythonCmd = "py" }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $pythonCmd = "python" }
if (-not $pythonCmd) { throw "Python 3 was not found. Run install_dependencies_windows.bat after installing Python 3." }

Write-Host "Running ULTRON local doctor before StarNet launch..." -ForegroundColor Green
& $pythonCmd ultron_operator.py doctor
if ($LASTEXITCODE -ne 0) { throw "ULTRON local doctor failed. Run install_dependencies_windows.bat and retry." }

Write-Host "Creating a verified pre-launch backup when local state exists..." -ForegroundColor Green
& $pythonCmd ultron_operator.py backup --skip-empty
if ($LASTEXITCODE -ne 0) { throw "ULTRON local-state backup failed; launch stopped to protect state." }

Need-Command "git"
Need-Command "node"
Need-Command "npm"

$defaultStarNet = Join-Path $HOME "Documents\starnet-replica"
$starNetDir = Read-Host "StarNet source folder [$defaultStarNet]"
if ([string]::IsNullOrWhiteSpace($starNetDir)) { $starNetDir = $defaultStarNet }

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

try {
  Write-Host "Starting StarNet at http://127.0.0.1:8787 ..." -ForegroundColor Green
  $cmd = "cd /d `"$starNetDir`" && npm start"
  $star = Start-Process -FilePath "cmd.exe" -ArgumentList "/k", $cmd -PassThru

  $linked = $false
  for ($i = 0; $i -lt 60; $i++) {
    try {
      $health = Invoke-RestMethod -Uri "http://127.0.0.1:8787/health" -TimeoutSec 2
      if ($health) { $linked = $true; break }
    } catch { Start-Sleep -Milliseconds 500 }
  }
  if (-not $linked) {
    Write-Host "StarNet did not answer /health yet. ULTRON will still start; Production Launch will show the failed readiness dependency." -ForegroundColor Yellow
  } else {
    Write-Host "StarNet health probe passed." -ForegroundColor Green
  }

  Start-Process "http://127.0.0.1:8765/?view=launch"
  Write-Host "Starting ULTRON V0.50. In Production Launch: PASSIVE CHECKS -> PROBE ORACLE WEB -> ARM REVENUE MODE." -ForegroundColor Green
  & $pythonCmd runtime.py
} finally {
  Remove-Item Env:STARNET_API_KEY -ErrorAction SilentlyContinue
  $key = $null
}