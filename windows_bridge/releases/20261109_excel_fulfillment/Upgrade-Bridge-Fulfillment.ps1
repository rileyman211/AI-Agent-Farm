$ErrorActionPreference = 'Stop'
$root = 'F:\Documents\Ultron\_tools\GitHubBridge'
$candidate = Split-Path -Parent $PSCommandPath
$python = 'F:\Documents\Ultron\_tools\Python312\python.exe'
$task = 'ULTRON_ChatGPT_OpenClaw_Bridge'
$baseline = @{
    'bridge.py' = 'a3be4b9030d40f942853f2ede7eb2ab7fdb5fcda54532e398f84fee0fe5d01db'
    'trusted_jobs.py' = '61a352c0c488507e2363a8dd1304172a7b0f014926f414f567a23eb595ce664e'
}
$expectedCandidate = @{
    'bridge.py' = '9627fabfcb05fb487e44c378cc692c77842fee145dc7919ac9666442db3f073d'
    'trusted_jobs.py' = '47964fca94aa2decbe3515a05404a6d7447deb6a971ed874691816f80f749b68'
}
$newFiles = @('native_excel_pilot.py', 'native_excel_qa.py',
              'native_excel_fulfillment.py', 'native_excel_fulfillment_qa.py',
              'test_excel_fulfillment.py')
$allFiles = @('bridge.py', 'trusted_jobs.py') + $newFiles

function Assert-Hash([string]$path, [string]$expected) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing file: $path" }
    $actual = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actual -ne $expected) { throw "Hash mismatch: $path" }
}

foreach ($name in $baseline.Keys) { Assert-Hash (Join-Path $root $name) $baseline[$name] }
foreach ($name in $expectedCandidate.Keys) { Assert-Hash (Join-Path $candidate $name) $expectedCandidate[$name] }
foreach ($name in $newFiles) {
    if (Test-Path -LiteralPath (Join-Path $root $name)) { throw "Would overwrite existing file: $name" }
    if (-not (Test-Path -LiteralPath (Join-Path $candidate $name) -PathType Leaf)) { throw "Missing candidate: $name" }
}
$current = Get-ScheduledTask -TaskName $task
if ($current.State -ne 'Running') { throw "Expected running bridge task; observed $($current.State)" }
$inflight = Get-ChildItem -LiteralPath (Join-Path $root 'state') -Filter 'issue-*.json' -File |
    ForEach-Object { try { Get-Content -LiteralPath $_.FullName -Raw | ConvertFrom-Json } catch { $null } } |
    Where-Object { $_ -and $_.state -eq 'IN_FLIGHT_OR_UNKNOWN' }
if ($inflight) { throw 'A bridge task is in flight or uncertain; no upgrade attempted' }

Push-Location $candidate
try {
    & $python -m pytest test_bridge.py test_trusted_jobs.py test_excel_fulfillment.py -q
    if ($LASTEXITCODE -ne 0) { throw 'Candidate tests failed' }
} finally { Pop-Location }

$backup = Join-Path $root ('backup-bridge-fulfillment-' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
New-Item -ItemType Directory -Path $backup | Out-Null
foreach ($name in $baseline.Keys) { Copy-Item -LiteralPath (Join-Path $root $name) -Destination (Join-Path $backup $name) }
$stopped = $false
$installed = $false
try {
    Stop-ScheduledTask -TaskName $task
    $stopped = $true
    for ($i = 0; $i -lt 20; $i++) {
        $process = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*GitHubBridge\bridge.py*' }
        if (-not $process) { break }
        Start-Sleep -Milliseconds 500
    }
    if ($process) { throw 'Bridge process did not stop' }
    foreach ($name in $allFiles) { Copy-Item -LiteralPath (Join-Path $candidate $name) -Destination (Join-Path $root $name) }
    $installed = $true
    foreach ($name in $allFiles) {
        $hash = (Get-FileHash -LiteralPath (Join-Path $candidate $name) -Algorithm SHA256).Hash.ToLowerInvariant()
        Assert-Hash (Join-Path $root $name) $hash
    }
    Push-Location $root
    try {
        & $python -m pytest test_bridge.py test_trusted_jobs.py test_excel_fulfillment.py -q
        if ($LASTEXITCODE -ne 0) { throw 'Installed bridge tests failed' }
    } finally { Pop-Location }
    Start-ScheduledTask -TaskName $task
    Start-Sleep -Seconds 2
    if ((Get-ScheduledTask -TaskName $task).State -ne 'Running') { throw 'Bridge task did not restart' }
    Write-Output "UPGRADE_OK backup=$backup"
} catch {
    $reason = $_.Exception.Message
    if ($installed) {
        foreach ($name in $baseline.Keys) { Copy-Item -LiteralPath (Join-Path $backup $name) -Destination (Join-Path $root $name) -Force }
        foreach ($name in $newFiles) { Remove-Item -LiteralPath (Join-Path $root $name) -Force -ErrorAction SilentlyContinue }
    }
    if ($stopped) { Start-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue }
    throw "Upgrade failed and rollback attempted: $reason"
}
