param()

$ErrorActionPreference = 'Stop'
$sid = [Environment]::GetEnvironmentVariable('TWILIO_ACCOUNT_SID','User')
$token = [Environment]::GetEnvironmentVariable('TWILIO_AUTH_TOKEN','User')
$to = [Environment]::GetEnvironmentVariable('ULTRON_SMS_TO','User')

if ([string]::IsNullOrWhiteSpace($sid) -or [string]::IsNullOrWhiteSpace($token) -or [string]::IsNullOrWhiteSpace($to)) {
    throw 'Twilio SID/Auth Token/destination are not saved yet. Run the main ULTRON Twilio setup first.'
}

Write-Host ''
Write-Host 'ULTRON TWILIO TRIAL NUMBER FIX' -ForegroundColor Cyan
Write-Host 'Twilio trial accounts require the assigned trial SMS number shown in Console > Messaging > Try out SMS.' -ForegroundColor Yellow
Write-Host 'Use the number shown there as the FROM number for your verified recipient.' -ForegroundColor Yellow
Write-Host ''

$from = [Environment]::GetEnvironmentVariable('TWILIO_FROM_NUMBER','User')
if ([string]::IsNullOrWhiteSpace($from)) {
    $from = Read-Host 'Paste the assigned Twilio trial FROM number (example +15551234567)'
}
if ([string]::IsNullOrWhiteSpace($from)) { throw 'Assigned trial number is required.' }

[Environment]::SetEnvironmentVariable('TWILIO_FROM_NUMBER',$from.Trim(),'User')
[Environment]::SetEnvironmentVariable('ULTRON_TWILIO_TRIAL','1','User')

$pair = '{0}:{1}' -f $sid,$token
$basic = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes($pair))
$uri = 'https://api.twilio.com/2010-04-01/Accounts/{0}/Messages.json' -f $sid
$body = @{ To=$to; From=$from.Trim(); Body='sms_internal_alerts' }

Write-Host ''
Write-Host 'Sending trial-safe ULTRON test SMS...' -ForegroundColor Yellow
try {
    $result = Invoke-RestMethod -Method Post -Uri $uri -Headers @{ Authorization = "Basic $basic" } -Body $body -ContentType 'application/x-www-form-urlencoded'
    Write-Host ('TEST SENT: ' + $result.sid) -ForegroundColor Green
} catch {
    Write-Host 'TEST FAILED.' -ForegroundColor Red
    if ($_.ErrorDetails.Message) { Write-Host $_.ErrorDetails.Message -ForegroundColor Red } else { Write-Host $_.Exception.Message -ForegroundColor Red }
    throw
}

$root='F:\Documents\Ultron\ULTRON_CURRENT\src'
$python='C:\Users\Riley\AppData\Local\Programs\Python\Python313\python.exe'
Get-CimInstance Win32_Process |
    Where-Object { $_.CommandLine -like '*ULTRON_SMS_WATCHER_WINDOWS.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

Start-Process -FilePath $python -ArgumentList @((Join-Path $root 'ULTRON_SMS_WATCHER_WINDOWS.py')) -WindowStyle Hidden
Write-Host 'ULTRON SMS watcher restarted hidden in trial-safe mode.' -ForegroundColor Green