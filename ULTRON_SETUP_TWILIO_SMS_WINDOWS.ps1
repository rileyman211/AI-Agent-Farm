param()

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = 'C:\Users\Riley\AppData\Local\Programs\Python\Python313\python.exe'
if (-not (Test-Path $python)) { $python = 'py' }

Write-Host ''
Write-Host 'ULTRON TWILIO SMS SETUP' -ForegroundColor Cyan
Write-Host 'Credentials stay in your Windows user environment and are never written to GitHub.' -ForegroundColor DarkGray
Write-Host ''

$sid = Read-Host 'Twilio Account SID'
$secureToken = Read-Host 'Twilio Auth Token' -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)
try { $token = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }

$from = Read-Host 'Twilio SMS-enabled FROM number (example +15551234567)'
$to = [Environment]::GetEnvironmentVariable('ULTRON_SMS_TO', 'User')
if ([string]::IsNullOrWhiteSpace($to)) {
    $to = Read-Host 'Your TO mobile number (example +17275551234)'
} else {
    Write-Host 'Using the ULTRON SMS destination already saved locally.' -ForegroundColor DarkGray
}

if ([string]::IsNullOrWhiteSpace($sid) -or [string]::IsNullOrWhiteSpace($token) -or [string]::IsNullOrWhiteSpace($from) -or [string]::IsNullOrWhiteSpace($to)) {
    throw 'All four values are required.'
}

[Environment]::SetEnvironmentVariable('TWILIO_ACCOUNT_SID', $sid.Trim(), 'User')
[Environment]::SetEnvironmentVariable('TWILIO_AUTH_TOKEN', $token.Trim(), 'User')
[Environment]::SetEnvironmentVariable('TWILIO_FROM_NUMBER', $from.Trim(), 'User')
[Environment]::SetEnvironmentVariable('ULTRON_SMS_TO', $to.Trim(), 'User')

$env:TWILIO_ACCOUNT_SID = $sid.Trim()
$env:TWILIO_AUTH_TOKEN = $token.Trim()
$env:TWILIO_FROM_NUMBER = $from.Trim()
$env:ULTRON_SMS_TO = $to.Trim()

Write-Host ''
Write-Host 'Sending ULTRON test SMS...' -ForegroundColor Yellow

$pair = '{0}:{1}' -f $env:TWILIO_ACCOUNT_SID, $env:TWILIO_AUTH_TOKEN
$basic = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes($pair))
$uri = 'https://api.twilio.com/2010-04-01/Accounts/{0}/Messages.json' -f $env:TWILIO_ACCOUNT_SID
$body = @{
    To   = $env:ULTRON_SMS_TO
    From = $env:TWILIO_FROM_NUMBER
    Body = 'ULTRON SMS alerts are connected. Human-gate, buyer-reply, and verified-payment alerts are armed.'
}
$result = Invoke-RestMethod -Method Post -Uri $uri -Headers @{ Authorization = "Basic $basic" } -Body $body -ContentType 'application/x-www-form-urlencoded'
Write-Host ('TEST SENT: ' + $result.sid) -ForegroundColor Green

Get-CimInstance Win32_Process |
    Where-Object { $_.CommandLine -like '*ULTRON_SMS_WATCHER_WINDOWS.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

if ($python -eq 'py') {
    Start-Process -FilePath 'py' -ArgumentList @('-3', (Join-Path $root 'ULTRON_SMS_WATCHER_WINDOWS.py')) -WindowStyle Hidden
} else {
    Start-Process -FilePath $python -ArgumentList @((Join-Path $root 'ULTRON_SMS_WATCHER_WINDOWS.py')) -WindowStyle Hidden
}
Write-Host 'ULTRON SMS watcher is running hidden in the background.' -ForegroundColor Green