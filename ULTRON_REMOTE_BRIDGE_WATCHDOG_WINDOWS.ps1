param(
  [switch]$Install,
  [switch]$Remove,
  [switch]$Ensure,
  [switch]$KeepAwake
)

$ErrorActionPreference = "Stop"
$TaskName = "ULTRON Remote Chat Bridge"
$Root = $PSScriptRoot
$DataDir = Join-Path $Root "data"
$LogPath = Join-Path $DataDir "remote_bridge.log"
$CliOutPath = Join-Path $DataDir "remote_bridge_cli_stdout.log"
$CliErrPath = Join-Path $DataDir "remote_bridge_cli_stderr.log"
$StatePath = Join-Path $DataDir "remote_bridge_state.json"
$AuthPath = Join-Path $env:USERPROFILE ".desktop-commander-device\device.json"
$MaxBridgeAgeHours = 24

function Write-BridgeLog([string]$Message) {
  New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
  $line = "$(Get-Date -Format o)  $Message"
  Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8
  Write-Host $Message
}

function Resolve-NodePath {
  $cmd = Get-Command node.exe -ErrorAction SilentlyContinue
  if ($cmd -and (Test-Path -LiteralPath $cmd.Source)) { return $cmd.Source }
  $candidates = @(
    (Join-Path $env:ProgramFiles "nodejs\node.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\nodejs\node.exe")
  ) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }
  if ($candidates.Count -gt 0) { return [string]$candidates[0] }
  return $null
}

function Resolve-CachedDesktopCommanderEntry {
  $root = Join-Path $env:LOCALAPPDATA "npm-cache\_npx"
  if (-not (Test-Path -LiteralPath $root)) { return $null }
  try {
    $matches = @(Get-ChildItem -LiteralPath $root -Recurse -File -Filter "index.js" -ErrorAction SilentlyContinue |
      Where-Object { $_.FullName -like "*\node_modules\@wonderwhy-er\desktop-commander\dist\index.js" } |
      Sort-Object LastWriteTime -Descending)
    if ($matches.Count -gt 0) { return [string]$matches[0].FullName }
  } catch {}
  return $null
}

function Resolve-NpxPath {
  $cmd = Get-Command npx.cmd -ErrorAction SilentlyContinue
  if ($cmd -and (Test-Path -LiteralPath $cmd.Source)) { return $cmd.Source }
  $programFilesX86 = [Environment]::GetEnvironmentVariable("ProgramFiles(x86)")
  $candidates = @(
    (Join-Path $env:ProgramFiles "nodejs\npx.cmd"),
    $(if ($programFilesX86) { Join-Path $programFilesX86 "nodejs\npx.cmd" } else { $null }),
    (Join-Path $env:LOCALAPPDATA "Programs\nodejs\npx.cmd"),
    (Join-Path $env:APPDATA "npm\npx.cmd")
  ) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }
  if ($candidates.Count -gt 0) { return [string]$candidates[0] }
  if (Test-Path -LiteralPath $StatePath) {
    try {
      $state = Get-Content -LiteralPath $StatePath -Raw -Encoding UTF8 | ConvertFrom-Json
      if ($state.npx_path -and (Test-Path -LiteralPath ([string]$state.npx_path))) { return [string]$state.npx_path }
    } catch {}
  }
  return $null
}

function Save-BridgeState([string]$NpxPath) {
  New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
  @{
    version = 2
    npx_path = $NpxPath
    updated_at = (Get-Date).ToString("o")
  } | ConvertTo-Json | Set-Content -LiteralPath $StatePath -Encoding UTF8
}

function Get-KeepAwakeProcesses {
  try {
    $scriptName = [regex]::Escape([System.IO.Path]::GetFileName($PSCommandPath))
    return @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
      $cmd = [string]$_.CommandLine
      $cmd -match $scriptName -and $cmd -match '(^|\s)-KeepAwake(\s|$)'
    })
  } catch {
    return @()
  }
}

function Start-KeepAwake {
  $existing = @(Get-KeepAwakeProcesses)
  if ($existing.Count -gt 0) {
    if ($existing.Count -gt 1) {
      $keep = $existing | Sort-Object ProcessId | Select-Object -First 1
      foreach ($row in $existing) {
        if ([int]$row.ProcessId -ne [int]$keep.ProcessId) {
          try { Stop-Process -Id ([int]$row.ProcessId) -Force -ErrorAction SilentlyContinue } catch {}
        }
      }
      Write-BridgeLog "Pruned duplicate no-sleep keepers; retained PID $($keep.ProcessId)."
    }
    return
  }
  $args = '-NoLogo -NoProfile -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -KeepAwake'
  Start-Process -FilePath "powershell.exe" -ArgumentList $args -WindowStyle Hidden
  Write-BridgeLog "Started Windows no-sleep keeper for persistent remote control."
}

function Run-KeepAwake {
  Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class UltronExecutionState {
    [DllImport("kernel32.dll")]
    public static extern uint SetThreadExecutionState(uint esFlags);
}
'@
  $continuous = [uint32]::Parse("80000000", [Globalization.NumberStyles]::HexNumber)
  $systemRequired = [uint32]1
  $flags = $continuous -bor $systemRequired
  while ($true) {
    [void][UltronExecutionState]::SetThreadExecutionState($flags)
    Start-Sleep -Seconds 45
  }
}

function Get-ProcessAgeHours($ProcessRow) {
  try {
    $p = Get-Process -Id ([int]$ProcessRow.ProcessId) -ErrorAction Stop
    return ((Get-Date) - $p.StartTime).TotalHours
  } catch {
    return 0
  }
}

function Get-BridgeProcesses {
  try {
    return @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
      $cmd = [string]$_.CommandLine
      $cmd -match 'desktop-commander' -and $cmd -match '(^|\s)remote(\s|$)'
    })
  } catch {
    return @()
  }
}

function Ensure-BridgeRunning {
  if (-not (Test-Path -LiteralPath $AuthPath)) {
    Write-BridgeLog "Desktop Commander saved device session is missing: $AuthPath. Manual device authorization is required once."
    return 5
  }

  $node = Resolve-NodePath
  $entry = Resolve-CachedDesktopCommanderEntry
  $npx = Resolve-NpxPath
  if ((-not $node -or -not $entry) -and -not $npx) {
    Write-BridgeLog "Desktop Commander Remote not started: neither cached Node CLI nor npx.cmd could be resolved."
    return 2
  }
  if ($npx) { Save-BridgeState $npx }

  $existing = Get-BridgeProcesses
  if ($existing.Count -gt 0) {
    $oldestHours = ($existing | ForEach-Object { Get-ProcessAgeHours $_ } | Measure-Object -Maximum).Maximum
    Write-BridgeLog "Desktop Commander Remote healthy process already running (PID $($existing[0].ProcessId), age $([math]::Round($oldestHours,2))h). No restart needed."
    return 0
  }

  New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
  if ($node -and $entry) {
    $entryArg = '"' + $entry + '"'
    $proc = Start-Process -FilePath $node -ArgumentList @($entryArg, "remote", "--debug") -WindowStyle Hidden -RedirectStandardOutput $CliOutPath -RedirectStandardError $CliErrPath -PassThru
    Write-BridgeLog "Requested Desktop Commander Remote direct hidden start through cached CLI (PID $($proc.Id))."
  } else {
    $quotedNpx = '"' + $npx + '"'
    $quotedLog = '"' + $CliOutPath + '"'
    $quotedErr = '"' + $CliErrPath + '"'
    $cmd = "$quotedNpx -y @wonderwhy-er/desktop-commander@latest remote --debug 1>>$quotedLog 2>>$quotedErr"
    $proc = Start-Process -FilePath "cmd.exe" -ArgumentList "/d", "/c", $cmd -WindowStyle Hidden -PassThru
    Write-BridgeLog "Requested Desktop Commander Remote npx fallback start (wrapper PID $($proc.Id))."
  }
  for ($attempt = 1; $attempt -le 20; $attempt++) {
    Start-Sleep -Seconds 1
    $started = Get-BridgeProcesses
    if ($started.Count -gt 0) {
      Write-BridgeLog "Desktop Commander Remote process observed (PID $($started[0].ProcessId)) after $attempt second(s). Debug logging enabled."
      return 0
    }
  }

  Write-BridgeLog "Desktop Commander Remote start was requested but no matching process was observed after 20 seconds."
  return 3
}

function Install-StartupFallback {
  # If Task Scheduler registration is denied, launch -Ensure invisibly at sign-in.
  # One logon event, never periodic polling or fullscreen focus stealing.
  $startup = [Environment]::GetFolderPath('Startup')
  if (-not $startup) {
    Write-BridgeLog "Desktop Commander startup fallback unavailable: Startup folder unresolved."
    return 4
  }
  $vbsPath = Join-Path $startup "ULTRON_Remote_Bridge.vbs"
  $launch = 'powershell.exe -NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -Ensure'
  $escaped = $launch.Replace('"', '""')
  $vbs = 'Set bridgeShell = CreateObject("WScript.Shell")' + [Environment]::NewLine + 'bridgeShell.Run "' + $escaped + '", 0, False' + [Environment]::NewLine
  try {
    [System.IO.File]::WriteAllText($vbsPath, $vbs, [System.Text.UTF8Encoding]::new($false))
    Write-BridgeLog "Installed Desktop Commander hidden current-user Startup folder; no periodic polling task."
    return (Ensure-BridgeRunning)
  } catch {
    Write-BridgeLog ("Desktop Commander startup fallback failed: " + $_.Exception.Message)
    return 4
  }
}

function Install-BridgeTask {
  $npx = Resolve-NpxPath
  if ($npx) { Save-BridgeState $npx }
  $taskArgs = '-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -Ensure'

  # Prefer a hidden logon-only task. ULTRON handles its own runtime recovery;
  # Desktop Commander should not poll periodically or steal focus from games.
  try {
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $taskArgs
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 5)
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-BridgeLog "Installed low-overhead Desktop Commander bridge: hidden launch at logon only; no periodic polling task."
    return (Ensure-BridgeRunning)
  } catch {
    Write-BridgeLog ("ScheduledTasks API registration failed; using schtasks fallback: " + $_.Exception.Message)
  }

  $taskCommand = 'powershell.exe ' + $taskArgs
  & schtasks.exe /Create /F /SC ONLOGON /TN $TaskName /TR $taskCommand | Out-Null
  if ($LASTEXITCODE -ne 0) {
    Write-BridgeLog "Failed to create Desktop Commander Remote logon task (exit $LASTEXITCODE); using Startup fallback."
    return (Install-StartupFallback)
  }
  Write-BridgeLog "Installed Desktop Commander hidden logon-only fallback: $TaskName"
  return (Ensure-BridgeRunning)
}

function Remove-BridgeTask {
  & schtasks.exe /Delete /F /TN $TaskName *> $null
  $startup = [Environment]::GetFolderPath('Startup')
  if ($startup) {
    $fallbackPath = Join-Path $startup "ULTRON_Remote_Bridge.vbs"
    if (Test-Path -LiteralPath $fallbackPath) {
      Remove-Item -LiteralPath $fallbackPath -Force -ErrorAction SilentlyContinue
    }
  }
  foreach ($row in (Get-KeepAwakeProcesses)) {
    try { Stop-Process -Id ([int]$row.ProcessId) -Force -ErrorAction SilentlyContinue } catch {}
  }
  Write-BridgeLog "Removed Desktop Commander watchdog task and persistent no-sleep keeper. Existing bridge process was left running."
  return 0
}

try {
  if ($KeepAwake) {
    Run-KeepAwake
    exit 0
  }
  if ($Remove) {
    exit (Remove-BridgeTask)
  }
  if ($Install) {
    exit (Install-BridgeTask)
  }
  exit (Ensure-BridgeRunning)
} catch {
  Write-BridgeLog ("Remote bridge watchdog error: " + $_.Exception.Message)
  exit 1
}