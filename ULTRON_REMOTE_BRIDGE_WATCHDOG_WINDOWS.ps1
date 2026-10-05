param(
  [switch]$Install,
  [switch]$Remove,
  [switch]$Ensure
)

$ErrorActionPreference = "Stop"
$TaskName = "ULTRON Remote Chat Bridge"
$Root = $PSScriptRoot
$DataDir = Join-Path $Root "data"
$LogPath = Join-Path $DataDir "remote_bridge.log"

function Write-BridgeLog([string]$Message) {
  New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
  $line = "$(Get-Date -Format o)  $Message"
  Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8
  Write-Host $Message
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
  $existing = Get-BridgeProcesses
  if ($existing.Count -gt 0) {
    Write-BridgeLog "Desktop Commander Remote already running (PID $($existing[0].ProcessId))."
    return 0
  }

  $npx = Get-Command npx.cmd -ErrorAction SilentlyContinue
  if (-not $npx) {
    Write-BridgeLog "Desktop Commander Remote not started: npx.cmd is unavailable."
    return 2
  }

  New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
  $quotedNpx = '"' + $npx.Source + '"'
  $quotedLog = '"' + $LogPath + '"'
  $cmd = "$quotedNpx -y @wonderwhy-er/desktop-commander@latest remote >> $quotedLog 2>&1"

  Start-Process -FilePath "cmd.exe" -ArgumentList "/d", "/c", $cmd -WindowStyle Hidden
  Start-Sleep -Seconds 3

  $started = Get-BridgeProcesses
  if ($started.Count -gt 0) {
    Write-BridgeLog "Desktop Commander Remote started (PID $($started[0].ProcessId))."
    return 0
  }

  Write-BridgeLog "Desktop Commander Remote start was requested but no matching process was observed yet."
  return 3
}

function Install-BridgeTask {
  $taskArgs = '-NoLogo -NoProfile -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -Ensure'

  # Prefer the ScheduledTasks API so the bridge can recover at logon, every
  # five minutes, after missed runs, and can wake the PC when Windows permits it.
  try {
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $taskArgs
    $triggers = @(
      (New-ScheduledTaskTrigger -AtLogOn),
      (New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650))
    )
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings -Force | Out-Null
    Write-BridgeLog "Installed resilient Desktop Commander Remote watchdog task: $TaskName (logon + 5m + WakeToRun)"
    return (Ensure-BridgeRunning)
  } catch {
    Write-BridgeLog ("ScheduledTasks API registration failed; using schtasks fallback: " + $_.Exception.Message)
  }

  $taskCommand = 'powershell.exe ' + $taskArgs
  & schtasks.exe /Create /F /SC MINUTE /MO 5 /TN $TaskName /TR $taskCommand | Out-Null
  if ($LASTEXITCODE -ne 0) {
    Write-BridgeLog "Failed to create Desktop Commander Remote watchdog task (exit $LASTEXITCODE)."
    return 4
  }
  Write-BridgeLog "Installed Desktop Commander Remote watchdog task using 5-minute fallback: $TaskName"
  return (Ensure-BridgeRunning)
}

function Remove-BridgeTask {
  & schtasks.exe /Delete /F /TN $TaskName *> $null
  Write-BridgeLog "Removed Desktop Commander Remote watchdog task if present. Existing bridge process was left running."
  return 0
}

try {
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
