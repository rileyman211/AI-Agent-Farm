param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[0-9a-fA-F]{40}$')]
    [string]$SourceCommit,
    [string]$InstalledRoot = 'F:\Documents\Ultron\ULTRON_CURRENT\src',
    [string]$WorkRoot = $env:TEMP
)

$ErrorActionPreference = 'Stop'
if (-not [System.IO.Path]::IsPathRooted($InstalledRoot)) {
    throw 'InstalledRoot must be an explicit absolute Windows path.'
}
if ($WorkRoot -notmatch '^[A-Za-z]:[\\/]' -or
    -not (Test-Path -LiteralPath $WorkRoot -PathType Container)) {
    throw 'WorkRoot must be an existing drive-rooted Windows directory, for example F:\.'
}
$Git = Get-Command git.exe -ErrorAction SilentlyContinue
if (-not $Git) { throw 'Git is required to verify the pinned test checkout.' }
$Head = & $Git.Source -C $PSScriptRoot rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $Head.Trim() -ne $SourceCommit) {
    throw 'Checkout HEAD differs from the explicitly reviewed source commit. No tests were run.'
}
$Dirty = & $Git.Source -C $PSScriptRoot -c core.fsmonitor=false status --porcelain=v1 --untracked-files=no
if ($LASTEXITCODE -ne 0 -or $Dirty) {
    throw 'Tracked source files changed. Acceptance will not overwrite or test them.'
}
$Runner = Join-Path $PSScriptRoot 'tools\pc_acceptance.py'
if (-not (Test-Path -LiteralPath $Runner -PathType Leaf)) { throw 'Acceptance runner is missing.' }
$TestWork = Join-Path $WorkRoot ('ULTRON-PC-Acceptance-' + [guid]::NewGuid().ToString('N'))
$Launcher = Get-Command py.exe -ErrorAction SilentlyContinue
if ($Launcher) {
    & $Launcher.Source -3 -I $Runner --source-root $PSScriptRoot --source-commit $SourceCommit --work-dir $TestWork --installed-root $InstalledRoot
} else {
    $Launcher = Get-Command python.exe -ErrorAction SilentlyContinue
    if (-not $Launcher) { throw 'Python 3.10 or newer is required.' }
    & $Launcher.Source -I $Runner --source-root $PSScriptRoot --source-commit $SourceCommit --work-dir $TestWork --installed-root $InstalledRoot
}
$TestExit = $LASTEXITCODE
Write-Host ''
Write-Host 'Keep the local summary/logs. The installed runtime was not updated or restarted.'
exit $TestExit
