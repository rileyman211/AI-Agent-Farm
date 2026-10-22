$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# Idempotent live-host guard. Duplicate launchers/watchdogs must never kill a
# healthy or merely-busy farm. Set ULTRON_FORCE_RESTART=1 only for an explicit
# operator-requested restart.
if ($env:ULTRON_FORCE_RESTART -ne '1') {
    $listener = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
    if ($listener.Count -gt 0) {
        try {
            $existingHealth = Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/health" -TimeoutSec 4
            $existingModel = [string]$existingHealth.model
            if ($existingHealth.ok -and [string]$existingHealth.mode -eq 'ollama' -and ($existingModel -eq 'qwen3:8b' -or $existingModel -like 'qwen3:8b*')) {
                Write-Host "[OK] ULTRON is already healthy on port 8765. Preserving the running agents; no restart needed." -ForegroundColor Green
                exit 0
            }
            Write-Host "[GUARD] Port 8765 already has a responsive ULTRON listener. Preserving it to avoid interrupting active agents." -ForegroundColor Yellow
            Write-Host "        Set ULTRON_FORCE_RESTART=1 only when you intentionally want to replace it." -ForegroundColor DarkYellow
            exit 0
        } catch {
            Write-Host "[GUARD] Port 8765 is listening but the HTTP probe is busy/slow. Preserving the listener instead of converting a slow probe into a crash." -ForegroundColor Yellow
            Write-Host "        Set ULTRON_FORCE_RESTART=1 only for an explicit restart." -ForegroundColor DarkYellow
            exit 0
        }
    }
}

Write-Host "============================================================" -ForegroundColor Green
Write-Host "ULTRON v0.50 - DIRECT LOCAL OLLAMA + PUBLIC WEB RESEARCH" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
Write-Host ""
Write-Host "StarNet is NOT used for worker inference in this mode." -ForegroundColor Yellow
Write-Host "Model: qwen3:8b / Ollama local" -ForegroundColor Cyan
Write-Host "Research: bounded read-only public web tools" -ForegroundColor Cyan
Write-Host ""

function Resolve-Python {
    try {
        & py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { return @('py','-3') }
    } catch {}
    try {
        & python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { return @('python') }
    } catch {}
    throw "Python 3.10+ is required."
}

# PowerShell unwraps a function's one-element array into a scalar string.
# Keep command tokens as an array so the python-only fallback executes the
# complete command instead of indexing the first character ("p").
$Python = @(Resolve-Python)
function Run-Python([Parameter(ValueFromRemainingArguments=$true)][string[]]$Args) {
    if ($Python.Count -eq 2) { & $Python[0] $Python[1] @Args }
    else { & $Python[0] @Args }
    if ($LASTEXITCODE -ne 0) { throw "Python command failed: $($Args -join ' ')" }
}

Write-Host "[1/6] Running local doctor..." -ForegroundColor Cyan
Run-Python ultron_operator.py doctor

Write-Host "[2/6] Creating verified pre-launch backup..." -ForegroundColor Cyan
Run-Python ultron_operator.py backup --skip-empty

Write-Host "[3/6] Verifying Ollama + qwen3:8b..." -ForegroundColor Cyan
$tags = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 5
$models = @($tags.models | ForEach-Object { [string]$_.name })
$found = $false
foreach ($m in $models) {
    if ($m -eq "qwen3:8b" -or $m -like "qwen3:8b*") { $found = $true; break }
}
if (-not $found) {
    throw "Ollama is reachable, but qwen3:8b is not installed. Available: $($models -join ', ')"
}
Write-Host "      qwen3:8b ready." -ForegroundColor Green

Write-Host "[4/6] Configuring direct local provider..." -ForegroundColor Cyan
$env:ULTRON_MODE = "ollama"
$env:OLLAMA_MODEL = "qwen3:8b"
$env:OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
$env:OLLAMA_TEMPERATURE = "0.1"
$env:OLLAMA_NUM_CTX = "8192"
if (-not $env:ULTRON_AUTOMATION_CONCURRENCY) { $env:ULTRON_AUTOMATION_CONCURRENCY = "2" }
$env:ULTRON_COMMANDER_DETERMINISTIC = "1"
$env:ULTRON_LOCAL_WEB_RESEARCH = "1"
$env:ULTRON_WEB_TIMEOUT = "12"
$env:ULTRON_WEB_MAX_BYTES = "750000"
$env:ULTRON_HOST_TOOL_ROUNDS = "6"

Write-Host "[5/6] Checking existing ULTRON listener on port 8765..." -ForegroundColor Cyan
$existingRows = @()
try { $existingRows = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) } catch {}

if ($existingRows.Count -gt 0 -and $env:ULTRON_FORCE_RESTART -ne '1') {
    $healthyExisting = $false
    for ($probe = 1; $probe -le 3; $probe++) {
        try {
            $h = Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/health" -TimeoutSec 3
            $model = [string]$h.model
            if ($h.ok -and ([string]$h.mode).ToLower() -eq 'ollama' -and ($model -eq 'qwen3:8b' -or $model -like 'qwen3:8b*')) {
                $healthyExisting = $true
                break
            }
        } catch {}
        Start-Sleep -Milliseconds 500
    }
    if ($healthyExisting) {
        Write-Host "      Existing ULTRON runtime is healthy. Preserving active agents; no restart needed." -ForegroundColor Green
        exit 0
    }

    Write-Host "      Port 8765 is still owned by a live process but HTTP health is busy/unverified." -ForegroundColor Yellow
    Write-Host "      Preserving that runtime instead of killing active agents." -ForegroundColor Yellow
    Write-Host "      Set ULTRON_FORCE_RESTART=1 only for an intentional destructive restart." -ForegroundColor Yellow
    exit 0
}

if ($existingRows.Count -gt 0 -and $env:ULTRON_FORCE_RESTART -eq '1') {
    Write-Host "      ULTRON_FORCE_RESTART=1: stopping existing listener intentionally." -ForegroundColor Yellow
    foreach ($row in $existingRows) {
        if ([int]$row.OwningProcess -gt 0) {
            Stop-Process -Id ([int]$row.OwningProcess) -Force -ErrorAction SilentlyContinue
        }
    }
    Start-Sleep -Milliseconds 700
}

Write-Host "[6/6] Starting ULTRON direct-local farm..." -ForegroundColor Green
Write-Host "      Commander planning: deterministic" -ForegroundColor DarkGreen
Write-Host "      Worker inference: Ollama JSON mode" -ForegroundColor DarkGreen
Write-Host "      Live research: read-only web.search/web.fetch" -ForegroundColor DarkGreen
Write-Host ("      Physical mission concurrency: " + $env:ULTRON_AUTOMATION_CONCURRENCY + " / logical swarm: config-driven") -ForegroundColor DarkGreen

if ($env:ULTRON_OPEN_BROWSER -eq '1') {
    Start-Process "http://127.0.0.1:8765/?view=commander"
}
Run-Python runtime.py
