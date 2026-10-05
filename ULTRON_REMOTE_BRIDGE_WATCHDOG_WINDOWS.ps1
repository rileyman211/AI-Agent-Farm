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
$MaxBridgeAgeHours = 0.25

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

function Stop-BridgeProcesses([string]$Reason) {
  $rows = Get-BridgeProcesses
  foreach ($row in $rows) {
    try {
      & taskkill.exe /PID ([int]$row.ProcessId) /T /F *> $null
    } catch {
      try { Stop-Process -Id ([int]$row.ProcessId) -Force -ErrorAction SilentlyContinue } catch {}
    }
  }
  if ($rows.Count -gt 0) {
    Write-BridgeLog "Restarting Desktop Commander Remote: $Reason"
    Start-Sleep -Seconds 2
  }
}

function Recent-BridgeLogHasFatalSignal {
  try {
    $chunks = @()
    foreach ($path in @($LogPath, $CliOutPath, $CliErrPath)) {
      if (Test-Path -LiteralPath $path) {
        $chunks += ((Get-Content -LiteralPath $path -Tail 120 -ErrorAction SilentlyContinue) -join [Environment]::NewLine)
      }
    }
    if ($chunks.Count -eq 0) { return $false }
    $tail = $chunks -join [Environment]::NewLine
    return [bool]($tail -match '(?i)(authorization.*(?:failed|expired|revoked)|device.*revoked|invalid.*token|fatal|unhandled|not reachable)')
  } catch {
    return $false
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
  Start-KeepAwake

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
    if (Recent-BridgeLogHasFatalSignal) {
      Stop-BridgeProcesses "recent bridge log contains an authentication/channel fatal signal"
      $existing = @()
    } elseif ($oldestHours -ge $MaxBridgeAgeHours) {
      Stop-BridgeProcesses "proactive 15-minute bridge refresh to clear stale remote sessions"
      $existing = @()
    } else {
      Write-BridgeLog "Desktop Commander Remote already running (PID $($existing[0].ProcessId), age $([math]::Round($oldestHours,2))h)."
      return 0
    }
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

function Install-BridgeTask {
  $npx = Resolve-NpxPath
  if ($npx) { Save-BridgeState $npx }
  Start-KeepAwake
  $taskArgs = '-NoLogo -NoProfile -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -Ensure'

  # Prefer the ScheduledTasks API so the bridge can recover at logon, every
  # five minutes, after missed runs, and can wake the PC when Windows permits it.
  try {
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $taskArgs
    $triggers = @(
      (New-ScheduledTaskTrigger -AtLogOn),
      (New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 2) -RepetitionDuration (New-TimeSpan -Days 3650))
    )
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings -Force | Out-Null
    Write-BridgeLog "Installed resilient Desktop Commander watchdog: logon + 2m checks + WakeToRun + failure restart."
    return (Ensure-BridgeRunning)
  } catch {
    Write-BridgeLog ("ScheduledTasks API registration failed; using schtasks fallback: " + $_.Exception.Message)
  }

  $taskCommand = 'powershell.exe ' + $taskArgs
  & schtasks.exe /Create /F /SC MINUTE /MO 2 /TN $TaskName /TR $taskCommand | Out-Null
  if ($LASTEXITCODE -ne 0) {
    Write-BridgeLog "Failed to create Desktop Commander Remote watchdog task (exit $LASTEXITCODE)."
    return 4
  }
  Write-BridgeLog "Installed Desktop Commander watchdog using 2-minute fallback: $TaskName"
  return (Ensure-BridgeRunning)
}

function Remove-BridgeTask {
  & schtasks.exe /Delete /F /TN $TaskName *> $null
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
