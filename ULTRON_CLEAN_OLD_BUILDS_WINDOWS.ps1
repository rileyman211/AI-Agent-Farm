$ErrorActionPreference = 'Stop'

$Root = 'F:\Documents\Ultron'
$Canonical = Join-Path $Root 'ULTRON_CURRENT'
$Src = Join-Path $Canonical 'src'

Write-Host ('=' * 68)
Write-Host 'ULTRON - CLEAN OLD BUILDS'
Write-Host ('=' * 68)
Write-Host ''

$required = @(
    (Join-Path $Src 'runtime.py'),
    (Join-Path $Src 'ULTRON_VACATION_MODE_WINDOWS.py'),
    (Join-Path $Src 'ULTRON_VACATION_MODE_WINDOWS.bat'),
    (Join-Path $Src 'ULTRON_PROJECT_STATUS_WINDOWS.py')
)

foreach ($path in $required) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Canonical build is incomplete. Missing: $path"
    }
}

$py = $null
try {
    & py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" *> $null
    if ($LASTEXITCODE -eq 0) { $py = @('py','-3') }
} catch {}
if (-not $py) {
    try {
        & python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" *> $null
        if ($LASTEXITCODE -eq 0) { $py = @('python') }
    } catch {}
}
if (-not $py) { throw 'Python 3.10+ was not found.' }

Write-Host '[1/4] Verifying canonical build compiles...'
$compileTargets = @(
    (Join-Path $Src 'runtime.py'),
    (Join-Path $Src 'engine\commander.py'),
    (Join-Path $Src 'engine\runner.py'),
    (Join-Path $Src 'engine\queueing.py'),
    (Join-Path $Src 'ULTRON_VACATION_MODE_WINDOWS.py'),
    (Join-Path $Src 'ULTRON_PROJECT_STATUS_WINDOWS.py')
)
if ($py.Count -eq 2) {
    & $py[0] $py[1] -m py_compile @compileTargets
} else {
    & $py[0] -m py_compile @compileTargets
}
if ($LASTEXITCODE -ne 0) { throw 'Canonical build failed Python compile validation. Nothing was deleted.' }

Write-Host '[2/4] Finding old ULTRON build folders...'
$candidates = @()
Get-ChildItem -LiteralPath $Root -Directory -Force | ForEach-Object {
    $dir = $_
    if ($dir.FullName -eq $Canonical) { return }
    if (($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
        Write-Host "      SKIP reparse point: $($dir.FullName)"
        return
    }

    $name = $dir.Name
    if ($name -match '(?i)(backup|archive|state|data)') { return }
    if ($name -notmatch '(?i)^ultron([\s._-]*(v|version))?[\s._-]*[0-9]|^ultron[\s._-]+v|^ultron[\s._-]*(old|test|release)') { return }

    $looksLikeBuild = (
        (Test-Path -LiteralPath (Join-Path $dir.FullName 'src\runtime.py') -PathType Leaf) -or
        (Test-Path -LiteralPath (Join-Path $dir.FullName 'runtime.py') -PathType Leaf) -or
        (Test-Path -LiteralPath (Join-Path $dir.FullName 'src\engine') -PathType Container) -or
        (Test-Path -LiteralPath (Join-Path $dir.FullName 'engine') -PathType Container)
    )
    if ($looksLikeBuild) { $script:candidates += $dir }
}

if (-not $candidates) {
    Write-Host '      No old ULTRON build folders found.'
} else {
    $candidates | ForEach-Object { Write-Host "      OLD BUILD: $($_.FullName)" }
}

Write-Host '[3/4] Recording cleanup manifest inside canonical state...'
$manifestDir = Join-Path $Src 'data'
New-Item -ItemType Directory -Force -Path $manifestDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$manifestPath = Join-Path $manifestDir ("OLD_BUILD_CLEANUP_" + $stamp + ".json")
$manifest = [ordered]@{
    created_at = (Get-Date).ToString('o')
    canonical = $Canonical
    preserved = @(
        (Join-Path $Src 'data'),
        (Join-Path $Src 'runs'),
        (Join-Path $Src 'active_cash'),
        (Join-Path $Src 'outbox')
    )
    candidates = @($candidates | ForEach-Object { $_.FullName })
    deleted = @()
    skipped = @()
}
$manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $manifestPath -Encoding UTF8

Write-Host '[4/4] Removing old build folders...'
foreach ($dir in $candidates) {
    try {
        Remove-Item -LiteralPath $dir.FullName -Recurse -Force
        $manifest.deleted += $dir.FullName
        Write-Host "      DELETED: $($dir.FullName)"
    } catch {
        $manifest.skipped += [ordered]@{ path = $dir.FullName; error = $_.Exception.Message }
        Write-Host "      SKIPPED: $($dir.FullName) :: $($_.Exception.Message)"
    }
}
$manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $manifestPath -Encoding UTF8

Write-Host ''
Write-Host '[SUCCESS] ULTRON_CURRENT is the canonical install.'
Write-Host "Cleanup manifest: $manifestPath"
Write-Host 'Local data/state/runs inside ULTRON_CURRENT were preserved.'
Write-Host ''
