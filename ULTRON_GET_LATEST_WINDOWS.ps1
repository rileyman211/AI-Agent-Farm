param([switch]$NoStart)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoZip = 'https://github.com/rileyman211/AI-Agent-Farm/archive/refs/heads/main.zip'
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$BackupRoot = Join-Path $Root "_update_backups\$Stamp"
$TempRoot = Join-Path $env:TEMP "ultron-main-$Stamp"
$ZipPath = Join-Path $TempRoot 'main.zip'
$ExtractPath = Join-Path $TempRoot 'extract'

Write-Host "============================================================"
Write-Host "ULTRON - GET LATEST + VALIDATE + RESTART"
Write-Host "============================================================"
Write-Host ""
Write-Host "[1/7] Preparing safe update workspace..."
New-Item -ItemType Directory -Force -Path $BackupRoot,$TempRoot,$ExtractPath | Out-Null

$connectorBackup = $null
$connectorPath = Join-Path $Root 'config\connectors.json'
if (Test-Path $connectorPath) {
    $connectorBackup = Get-Content $connectorPath -Raw
}

Write-Host "[2/7] Downloading latest verified GitHub main..."
Invoke-WebRequest -Uri $RepoZip -OutFile $ZipPath -UseBasicParsing
Expand-Archive -Path $ZipPath -DestinationPath $ExtractPath -Force
$Source = Join-Path $ExtractPath 'AI-Agent-Farm-main'
if (-not (Test-Path (Join-Path $Source 'runtime.py'))) {
    throw "Downloaded repository did not contain runtime.py"
}

Write-Host "[3/7] Creating a targeted rollback backup of files the update can overwrite..."
$sourceFiles = Get-ChildItem -Path $Source -Recurse -File | Where-Object {
    $_.FullName -notmatch '\\.git\\' -and
    $_.FullName -notmatch '\\data\\' -and
    $_.FullName -notmatch '\\runs\\' -and
    $_.FullName -notmatch '\\outbox\\' -and
    $_.FullName -notmatch '\\inbox\\'
}
$backedUp = 0
foreach ($srcFile in $sourceFiles) {
    $relative = $srcFile.FullName.Substring($Source.Length).TrimStart('\')
    if ($relative -eq '.env' -or $relative -match '\.(sqlite3|db|log)$copyArgs = @(
    $Source, $Root, '/E',
    '/XD', '.git', 'data', 'runs', 'outbox', 'inbox', '_update_backups', 'node_modules', '.venv', 'venv', '__pycache__', 'dist', 'build',
    '/XF', '.env', '*.sqlite3', '*.db', '*.log',
    '/NFL', '/NDL', '/NJH', '/NJS', '/NP'
)
& robocopy @copyArgs | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Update robocopy failed with code $LASTEXITCODE" }

if ($null -ne $connectorBackup) {
    Set-Content -Path $connectorPath -Value $connectorBackup -Encoding UTF8
}

Write-Host "[5/7] Resolving Python and validating Commander..."
$Python = $null
try {
    & py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" 2>$null
    if ($LASTEXITCODE -eq 0) { $Python = @('py','-3') }
} catch {}
if (-not $Python) {
    try {
        & python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { $Python = @('python') }
    } catch {}
}
if (-not $Python) {
    throw "Python 3.10+ is required. Run ULTRON_PYTHON_WINDOWS.bat first."
}

function Invoke-Python([string[]]$Args) {
    if ($Python.Count -eq 2) {
        & $Python[0] $Python[1] @Args
    } else {
        & $Python[0] @Args
    }
    if ($LASTEXITCODE -ne 0) { throw "Python validation failed: $($Args -join ' ')" }
}

Push-Location $Root
try {
    Invoke-Python @('-m','py_compile','engine\commander.py','runtime.py')
    Invoke-Python @('-m','unittest','tests.test_commander_batch','-v')
    if (Get-Command node -ErrorAction SilentlyContinue) {
        & node --check frontend\app.js
        if ($LASTEXITCODE -ne 0) { throw "frontend/app.js syntax validation failed" }
    }
} catch {
    Write-Host ""
    Write-Host "[ROLLBACK] Validation failed. Restoring previous application files..."
    $rollbackArgs = @(
        $BackupRoot, $Root, '/E',
        '/XD', 'data', 'runs', 'outbox', 'inbox', '.git', '_update_backups', 'node_modules', '.venv', 'venv', '__pycache__', 'dist', 'build',
        '/XF', '.env', '*.sqlite3', '*.db', '*.log',
        '/NFL', '/NDL', '/NJH', '/NJS', '/NP'
    )
    & robocopy @rollbackArgs | Out-Null
    throw
} finally {
    Pop-Location
}

Write-Host "[6/7] Stopping only the old ULTRON runtime on port 8765, if present..."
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

Write-Host "[7/7] Update validated."
Write-Host "Commander Prompt + LIVE MONEY mode are installed."
Write-Host "Backup: $BackupRoot"

if (-not $NoStart) {
    Write-Host ""
    Write-Host "Starting ULTRON now..."
    Start-Process -FilePath (Join-Path $Root 'ULTRON_START_WINDOWS.bat') -WorkingDirectory $Root
}
) { continue }
    $current = Join-Path $Root $relative
    if (Test-Path $current) {
        $dest = Join-Path $BackupRoot $relative
        $destDir = Split-Path -Parent $dest
        if ($destDir) { New-Item -ItemType Directory -Force -Path $destDir | Out-Null }
        Copy-Item -LiteralPath $current -Destination $dest -Force
        $backedUp++
    }
}
Write-Host "      Backed up $backedUp application file(s)."

Write-Host "[4/7] Overlaying latest application code while preserving local state..."
$copyArgs = @(
    $Source, $Root, '/E',
    '/XD', '.git', 'data', 'runs', 'outbox', 'inbox', '_update_backups',
    '/XF', '.env', '*.sqlite3', '*.db', '*.log',
    '/NFL', '/NDL', '/NJH', '/NJS', '/NP'
)
& robocopy @copyArgs | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Update robocopy failed with code $LASTEXITCODE" }

if ($null -ne $connectorBackup) {
    Set-Content -Path $connectorPath -Value $connectorBackup -Encoding UTF8
}

Write-Host "[5/7] Resolving Python and validating Commander..."
$Python = $null
try {
    & py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" 2>$null
    if ($LASTEXITCODE -eq 0) { $Python = @('py','-3') }
} catch {}
if (-not $Python) {
    try {
        & python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { $Python = @('python') }
    } catch {}
}
if (-not $Python) {
    throw "Python 3.10+ is required. Run ULTRON_PYTHON_WINDOWS.bat first."
}

function Invoke-Python([string[]]$Args) {
    if ($Python.Count -eq 2) {
        & $Python[0] $Python[1] @Args
    } else {
        & $Python[0] @Args
    }
    if ($LASTEXITCODE -ne 0) { throw "Python validation failed: $($Args -join ' ')" }
}

Push-Location $Root
try {
    Invoke-Python @('-m','py_compile','engine\commander.py','runtime.py')
    Invoke-Python @('-m','unittest','tests.test_commander_batch','-v')
    if (Get-Command node -ErrorAction SilentlyContinue) {
        & node --check frontend\app.js
        if ($LASTEXITCODE -ne 0) { throw "frontend/app.js syntax validation failed" }
    }
} catch {
    Write-Host ""
    Write-Host "[ROLLBACK] Validation failed. Restoring previous application files..."
    $rollbackArgs = @(
        $BackupRoot, $Root, '/E',
        '/XD', 'data', 'runs', 'outbox', 'inbox', '.git', '_update_backups',
        '/XF', '.env', '*.sqlite3', '*.db', '*.log',
        '/NFL', '/NDL', '/NJH', '/NJS', '/NP'
    )
    & robocopy @rollbackArgs | Out-Null
    throw
} finally {
    Pop-Location
}

Write-Host "[6/7] Stopping only the old ULTRON runtime on port 8765, if present..."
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

Write-Host "[7/7] Update validated."
Write-Host "Commander Prompt + LIVE MONEY mode are installed."
Write-Host "Backup: $BackupRoot"

if (-not $NoStart) {
    Write-Host ""
    Write-Host "Starting ULTRON now..."
    Start-Process -FilePath (Join-Path $Root 'ULTRON_START_WINDOWS.bat') -WorkingDirectory $Root
}
