param(
    [string]$InstallRoot,
    [switch]$NoStart
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$GitHubHeaders = @{
    'Cache-Control' = 'no-cache'
    'Pragma' = 'no-cache'
    'User-Agent' = 'ULTRON-Updater'
}

function Invoke-GitHubRestWithRetry {
    param(
        [Parameter(Mandatory=$true)][string]$Uri,
        [int]$Attempts = 4
    )
    $last = $null
    for ($i = 1; $i -le $Attempts; $i++) {
        try {
            return Invoke-RestMethod -UseBasicParsing -Headers $GitHubHeaders -Uri $Uri
        } catch {
            $last = $_
            if ($i -lt $Attempts) { Start-Sleep -Seconds $i }
        }
    }
    throw $last
}

function Invoke-GitHubDownloadWithRetry {
    param(
        [Parameter(Mandatory=$true)][string[]]$Uris,
        [Parameter(Mandatory=$true)][string]$OutFile,
        [int]$AttemptsPerUri = 3
    )
    $errors = @()
    foreach ($uri in $Uris) {
        for ($i = 1; $i -le $AttemptsPerUri; $i++) {
            try {
                Invoke-WebRequest -UseBasicParsing -Headers $GitHubHeaders -Uri $uri -OutFile $OutFile
                if ((Test-Path -LiteralPath $OutFile) -and (Get-Item -LiteralPath $OutFile).Length -gt 0) {
                    return $uri
                }
                throw 'download produced an empty file'
            } catch {
                $errors += "$uri attempt ${i}: $($_.Exception.Message)"
                if ($i -lt $AttemptsPerUri) { Start-Sleep -Seconds $i }
            }
        }
    }
    throw ('GitHub download failed after retries: ' + ($errors -join ' | '))
}

function Test-SafeUltronRoot {
    param([string]$Candidate)
    if ([string]::IsNullOrWhiteSpace($Candidate)) { return $false }
    try {
        $clean = [Environment]::ExpandEnvironmentVariables([string]$Candidate)
        $clean = ($clean -replace '[\r\n]', '').Trim().Trim('"').Trim()
        if ([string]::IsNullOrWhiteSpace($clean)) { return $false }
        if ($clean -match '(?i)UPDATER_HOTFIX') { return $false }
        if ($clean -match '(?i)[\\/]_update_backups([\\/]|$)') { return $false }
        if ($clean -match '(?i)[\\/]_safe_batch_requeue_backup_[^\\/]+([\\/]|$)') { return $false }
        if ($clean -match '(?i)[\\/]\$RECYCLE\.BIN([\\/]|$)') { return $false }
        if ($clean -match '(?i)[\\/](System Volume Information|Recovery|Windows\.old|\$Windows\.~BT|\$Windows\.~WS)([\\/]|$)') { return $false }
        if ($clean -match '(?i)[\\/][^\\/]*MIGRATION_BACKUPS([\\/]|$)') { return $false }
        $resolved = (Resolve-Path -LiteralPath $clean -ErrorAction Stop).Path
        if (-not (Test-Path -LiteralPath (Join-Path $resolved 'runtime.py') -PathType Leaf)) { return $false }
        $dataDir = Join-Path $resolved 'data'
        if (-not (Test-Path -LiteralPath $dataDir -PathType Container)) { return $false }
        return $true
    } catch {
        return $false
    }
}

function Resolve-SafeInstallRoot {
    param([string]$RequestedRoot)

    $candidates = New-Object System.Collections.Generic.List[string]
    # Honor the root resolved by the launcher first, then prefer the canonical
    # ULTRON_CURRENT stateful install. Legacy v0.4 is fallback-only.
    if (-not [string]::IsNullOrWhiteSpace($env:ULTRON_INSTALL_ROOT)) { $candidates.Add($env:ULTRON_INSTALL_ROOT) }
    if (-not [string]::IsNullOrWhiteSpace($RequestedRoot)) { $candidates.Add($RequestedRoot) }
    $candidates.Add('F:\Documents\Ultron\ULTRON_CURRENT\src')
    $candidates.Add('F:\Documents\Ultron\Ultron v v0.4\src')
    if (-not [string]::IsNullOrWhiteSpace($env:USERPROFILE)) {
        $candidates.Add((Join-Path $env:USERPROFILE 'Documents\Ultron\ULTRON_CURRENT\src'))
        $candidates.Add((Join-Path $env:USERPROFILE 'Documents\Ultron\Ultron v v0.4\src'))
    }

    foreach ($raw in $candidates) {
        if (-not (Test-SafeUltronRoot $raw)) { continue }
        $clean = [Environment]::ExpandEnvironmentVariables([string]$raw)
        $clean = ($clean -replace '[\r\n]', '').Trim().Trim('"').Trim()
        return (Resolve-Path -LiteralPath $clean).Path
    }
    throw 'Could not resolve a safe ULTRON install root. No files were changed.'
}

$Root = Resolve-SafeInstallRoot $InstallRoot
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
    $connectorBackup = [System.IO.File]::ReadAllBytes($connectorPath)
}

Write-Host '[2/7] Resolving and downloading the exact GitHub main commit...'
$branch = Invoke-GitHubRestWithRetry -Uri $BranchApi
$HeadSha = [string]$branch.commit.sha
if ([string]::IsNullOrWhiteSpace($HeadSha) -or $HeadSha.Length -lt 7) {
    throw 'Could not resolve the current GitHub main commit SHA.'
}
Write-Host "      GitHub main: $HeadSha"
$RepoZipPrimary = "https://github.com/rileyman211/AI-Agent-Farm/archive/$HeadSha.zip"
$RepoZipFallback = "https://api.github.com/repos/rileyman211/AI-Agent-Farm/zipball/$HeadSha"
$DownloadedFrom = Invoke-GitHubDownloadWithRetry -Uris @($RepoZipPrimary, $RepoZipFallback) -OutFile $ZipPath
Write-Host "      Repository archive source: $DownloadedFrom"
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
    [System.IO.File]::WriteAllBytes($connectorPath, $connectorBackup)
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

    $frontendApp = Join-Path $Root 'frontend\app.js'
    if (-not (Test-Path -LiteralPath $frontendApp)) {
        throw 'frontend\app.js is missing after update.'
    }
    $frontendText = [IO.File]::ReadAllText($frontendApp)
    $expectedPrompt = 'excluding Price Marketing prospecting/services and excluding Etsy'
    $stalePrompt = 'Use the assets I already have: Price Marketing, my Wix site/blog'
    if (-not $frontendText.Contains($expectedPrompt)) {
        throw 'Updated frontend does not contain the required non-Price/non-Etsy Commander default.'
    }
    if ($frontendText.Contains($stalePrompt)) {
        throw 'Stale Price Marketing Commander default is still present after update.'
    }
    Write-Host '      Commander default prompt verified: NON-PRICE / NON-ETSY.' -ForegroundColor Green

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
        [System.IO.File]::WriteAllBytes($connectorPath, $connectorBackup)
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

Write-Host '[6.5/7] Running safe Commander recovery for allowlisted local-only failures...'
$RecoveryHelper = Join-Path $Root 'tools\requeue_latest_commander_safe_failures.py'
if (Test-Path -LiteralPath $RecoveryHelper) {
    $env:ULTRON_REQUEUE_ROOT = $Root
    & $PythonExe @PythonPrefix $RecoveryHelper
    $RecoveryExit = $LASTEXITCODE
    if ($RecoveryExit -eq 0) {
        Write-Host '      Safe Commander recovery requeued one or more eligible local jobs.'
    } elseif ($RecoveryExit -eq 5) {
        Write-Host '      No eligible safe Commander failures needed requeue.'
    } else {
        Write-Host "      [WARN] Safe Commander recovery exited with code $RecoveryExit. Update remains valid."
    }
} else {
    Write-Host '      [WARN] Safe Commander recovery helper is not present.'
}

Write-Host '[7/7] Update validated.'
Write-Host 'Commander Prompt + LIVE MONEY mode are installed.'
Write-Host "Rollback backup: $BackupRoot"

# Keep one canonical GET LATEST launcher visible. Preserve browser-created
# numbered duplicates under _legacy_launchers instead of deleting them.
$LegacyLaunchers = Join-Path $Root '_legacy_launchers'
$DuplicateLaunchers = Get-ChildItem -LiteralPath $Root -File -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -like 'ULTRON_GET_LATEST_WINDOWS (*).bat' -or $_.Name -like 'ULTRON_GET_LATEST_WINDOWS (*).ps1'
}
if ($DuplicateLaunchers) {
    New-Item -ItemType Directory -Force -Path $LegacyLaunchers | Out-Null
    foreach ($dup in $DuplicateLaunchers) {
        Move-Item -LiteralPath $dup.FullName -Destination (Join-Path $LegacyLaunchers $dup.Name) -Force
    }
    Write-Host ('      Archived {0} duplicate GET LATEST launcher(s) to _legacy_launchers.' -f @($DuplicateLaunchers).Count)
}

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
