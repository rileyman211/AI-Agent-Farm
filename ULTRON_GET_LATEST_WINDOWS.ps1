param(
    [Parameter(Mandatory=$true)]
    [string]$InstallRoot,
    [switch]$NoStart
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$Root = (Resolve-Path -LiteralPath $InstallRoot).Path
$BranchApi = 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$BackupRoot = Join-Path $Root "_update_backups\$Stamp"
$TempRoot = Join-Path $env:TEMP "ultron-main-$Stamp"
$ZipPath = Join-Path $TempRoot 'main.zip'
$ExtractPath = Join-Path $TempRoot 'extract'

Write-Host '============================================================'
Write-Host 'ULTRON - GET LATEST + VALIDATE + RESTART'
Write-Host '============================================================'
Write-Host ''
Write-Host "INSTALL ROOT: $Root"
Write-Host ''

Write-Host '[1/7] Preparing safe update workspace...'
New-Item -ItemType Directory -Force -Path $BackupRoot | Out-Null
New-Item -ItemType Directory -Force -Path $TempRoot | Out-Null
New-Item -ItemType Directory -Force -Path $ExtractPath | Out-Null

$connectorBackup = $null
$connectorPath = Join-Path $Root 'config\connectors.json'
if (Test-Path -LiteralPath $connectorPath) {
    $connectorBackup = Get-Content -LiteralPath $connectorPath -Raw
}

Write-Host '[2/7] Resolving and downloading the exact GitHub main commit...'
$branch = Invoke-RestMethod -Uri $BranchApi -Headers @{ 'Cache-Control'='no-cache'; 'Pragma'='no-cache' }
$HeadSha = [string]$branch.commit.sha
if ([string]::IsNullOrWhiteSpace($HeadSha) -or $HeadSha.Length -lt 7) {
    throw 'Could not resolve the current GitHub main commit SHA.'
}
Write-Host "      GitHub main: $HeadSha"
$RepoZip = "https://github.com/rileyman211/AI-Agent-Farm/archive/$HeadSha.zip"
Invoke-WebRequest -Uri $RepoZip -OutFile $ZipPath -UseBasicParsing -Headers @{ 'Cache-Control'='no-cache'; 'Pragma'='no-cache' }
Expand-Archive -Path $ZipPath -DestinationPath $ExtractPath -Force

$Source = Get-ChildItem -LiteralPath $ExtractPath -Directory | Select-Object -First 1 -ExpandProperty FullName
if (-not $Source) {
    throw 'Downloaded repository archive did not contain a source directory.'
}
if (-not (Test-Path -LiteralPath (Join-Path $Source 'runtime.py'))) {
    throw 'Downloaded repository did not contain runtime.py.'
}
if (-not (Test-Path -LiteralPath (Join-Path $Source 'engine\commander.py'))) {
    throw 'Downloaded repository did not contain engine\commander.py.'
}

Write-Host '[3/7] Creating targeted rollback backup...'
$sourceFiles = Get-ChildItem -LiteralPath $Source -Recurse -File
$backedUp = 0

foreach ($srcFile in $sourceFiles) {
    $relative = $srcFile.FullName.Substring($Source.Length).TrimStart([char[]]"\/")

    if ([string]::IsNullOrWhiteSpace($relative)) { continue }
    if ($relative -eq '.env') { continue }
    if ($relative -match '\.(sqlite3|db|log)$') { continue }

    $current = Join-Path $Root $relative
    if (Test-Path -LiteralPath $current) {
        $dest = Join-Path $BackupRoot $relative
        $destDir = Split-Path -Parent $dest
        if ($destDir) {
            New-Item -ItemType Directory -Force -Path $destDir | Out-Null
        }
        Copy-Item -LiteralPath $current -Destination $dest -Force
        $backedUp++
    }
}
Write-Host "      Backed up $backedUp application file(s)."

Write-Host '[4/7] Overlaying latest application code while preserving local state...'
$copyArgs = @(
    $Source,
    $Root,
    '/E',
    '/XD',
    '.git',
    'data',
    'runs',
    'outbox',
    'inbox',
    '_update_backups',
    'node_modules',
    '.venv',
    'venv',
    '__pycache__',
    'dist',
    'build',
    '/XF',
    '.env',
    '*.sqlite3',
    '*.db',
    '*.log',
    '/NFL',
    '/NDL',
    '/NJH',
    '/NJS',
    '/NP'
)

& robocopy @copyArgs | Out-Null
$copyExit = $LASTEXITCODE
if ($copyExit -ge 8) {
    throw "Update robocopy failed with code $copyExit."
}

if ($null -ne $connectorBackup) {
    Set-Content -LiteralPath $connectorPath -Value $connectorBackup -Encoding UTF8
}

Write-Host '[5/7] Resolving Python and validating Commander...'
$PythonExe = $null
$PythonPrefix = @()

try {
    & py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" *> $null
    if ($LASTEXITCODE -eq 0) {
        $PythonExe = 'py'
        $PythonPrefix = @('-3')
    }
} catch {}

if (-not $PythonExe) {
    try {
        & python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" *> $null
        if ($LASTEXITCODE -eq 0) {
            $PythonExe = 'python'
            $PythonPrefix = @()
        }
    } catch {}
}

if (-not $PythonExe) {
    throw 'Python 3.10+ is required. Run ULTRON_PYTHON_WINDOWS.bat first.'
}

function Invoke-UltronPython {
    param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Arguments)

    & $PythonExe @PythonPrefix @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python validation failed: $($Arguments -join ' ')"
    }
}

Push-Location $Root
try {
    Invoke-UltronPython -m py_compile engine\commander.py runtime.py
    Invoke-UltronPython -m unittest tests.test_commander_batch -v

    if (Get-Command node -ErrorAction SilentlyContinue) {
        & node --check frontend\app.js
        if ($LASTEXITCODE -ne 0) {
            throw 'frontend\app.js syntax validation failed.'
        }
    }
} catch {
    Write-Host ''
    Write-Host '[ROLLBACK] Validation failed. Restoring previous application files...' -ForegroundColor Yellow

    if (Test-Path -LiteralPath $BackupRoot) {
        $rollbackArgs = @(
            $BackupRoot,
            $Root,
            '/E',
            '/NFL',
            '/NDL',
            '/NJH',
            '/NJS',
            '/NP'
        )
        & robocopy @rollbackArgs | Out-Null
    }

    if ($null -ne $connectorBackup) {
        Set-Content -LiteralPath $connectorPath -Value $connectorBackup -Encoding UTF8
    }

    throw
} finally {
    Pop-Location
}

Write-Host '[6/7] Stopping only the old ULTRON runtime on port 8765, if present...'
try {
    $listeners = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
    foreach ($listener in $listeners) {
        $pidToStop = [int]$listener.OwningProcess
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$pidToStop" -ErrorAction SilentlyContinue

        if ($proc -and ($proc.CommandLine -match 'runtime\.py')) {
            Stop-Process -Id $pidToStop -Force -ErrorAction SilentlyContinue
        }
    }
} catch {}

Write-Host '[7/7] Update validated.'
Write-Host 'Commander Prompt + LIVE MONEY mode are installed.'
Write-Host "Rollback backup: $BackupRoot"

try {
    Remove-Item -LiteralPath $TempRoot -Recurse -Force -ErrorAction SilentlyContinue
} catch {}

if (-not $NoStart) {
    Write-Host ''
    Write-Host 'Starting ULTRON...'
    $launcher = Join-Path $Root 'ULTRON_LIVE_WINDOWS.bat'
    if (-not (Test-Path -LiteralPath $launcher)) {
        $launcher = Join-Path $Root 'ULTRON_START_WINDOWS.bat'
    }
    Start-Process -FilePath $launcher -WorkingDirectory $Root
}
