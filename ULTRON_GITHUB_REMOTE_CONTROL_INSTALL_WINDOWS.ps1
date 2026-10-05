param(
  [switch]$Remove
)

$ErrorActionPreference = "Stop"
$TaskName = "ULTRON GitHub Remote Control"
$Root = $PSScriptRoot
$Runner = Join-Path $Root "ULTRON_GITHUB_REMOTE_CONTROL_WINDOWS.bat"

if ($Remove) {
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
  Write-Host "[OK] Removed $TaskName"
  exit 0
}

if (-not (Test-Path -LiteralPath $Runner -PathType Leaf)) {
  throw "Missing remote-control runner: $Runner"
}

$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument ('/d /c ""' + $Runner + '""')
$triggers = @(
  (New-ScheduledTaskTrigger -AtLogOn),
  (New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650))
)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName

Write-Host "[OK] GitHub fallback control installed."
Write-Host "     Runs at logon and every 5 minutes."
Write-Host "     WakeToRun: enabled when supported by Windows/hardware."
Write-Host "     Only allowlisted ULTRON local commands can execute."
Write-Host "     External send/publish/spend/payment/account actions remain gated."
