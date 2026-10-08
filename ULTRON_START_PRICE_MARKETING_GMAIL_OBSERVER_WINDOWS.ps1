$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$script = Join-Path $root 'ULTRON_PRICE_MARKETING_GMAIL_OBSERVER_WINDOWS.py'

if (-not (Test-Path $script)) {
    Write-Host '[OBSERVER] Gmail observer worker is not present; skipping.' -ForegroundColor DarkYellow
    exit 0
}

$existing = @(
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like '*ULTRON_PRICE_MARKETING_GMAIL_OBSERVER_WINDOWS.py*' }
)
if ($existing.Count -gt 0) {
    Write-Host '[OBSERVER] Read-only Gmail outcome worker already running.' -ForegroundColor DarkGreen
    exit 0
}

$pythonExe = ''
try {
    $pythonExe = (& py -3 -c "import sys; print(sys.executable)" 2>$null | Select-Object -First 1).Trim()
} catch {}
if (-not $pythonExe) {
    try {
        $pythonExe = (& python -c "import sys; print(sys.executable)" 2>$null | Select-Object -First 1).Trim()
    } catch {}
}
if (-not $pythonExe) {
    Write-Host '[OBSERVER] Python unavailable; Gmail observer not started.' -ForegroundColor DarkYellow
    exit 0
}

$pythonPath = [System.IO.Path]::GetFullPath($pythonExe)
$pythonw = Join-Path ([System.IO.Path]::GetDirectoryName($pythonPath)) 'pythonw.exe'
$exe = if (Test-Path $pythonw) { $pythonw } else { $pythonPath }

Start-Process -FilePath $exe -ArgumentList @($script) -WorkingDirectory $root -WindowStyle Hidden
Write-Host '[OBSERVER] Started read-only Gmail outcome worker hidden.' -ForegroundColor DarkGreen
exit 0
