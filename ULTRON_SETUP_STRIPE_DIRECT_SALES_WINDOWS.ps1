$ErrorActionPreference = 'Stop'
Write-Host ''
Write-Host 'ULTRON STRIPE DIRECT-SALES WATCHER SETUP' -ForegroundColor Cyan
Write-Host 'Use a Stripe RESTRICTED live key with Checkout Sessions read access.' -ForegroundColor Yellow
Write-Host 'The key stays in your Windows user environment and is never written to GitHub.' -ForegroundColor DarkGray
Write-Host ''

$secure = Read-Host 'Paste the restricted live Stripe key (rk_live_...)' -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }

if ([string]::IsNullOrWhiteSpace($key)) { throw 'Restricted Stripe key is required.' }
if (-not $key.StartsWith('rk_live_')) { throw 'Use a live RESTRICTED Stripe key beginning with rk_live_. Do not use a publishable key.' }

[Environment]::SetEnvironmentVariable('ULTRON_STRIPE_RESTRICTED_KEY',$key.Trim(),'User')
$env:ULTRON_STRIPE_RESTRICTED_KEY=$key.Trim()

$auth=[Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes($env:ULTRON_STRIPE_RESTRICTED_KEY + ':'))
$headers=@{Authorization=('Basic ' + $auth)}
$uri='https://api.stripe.com/v1/checkout/sessions?payment_link=plink_1UNxA8IVP6IwaaNgI4mDu5oC&status=complete&limit=1'
try {
    $test=Invoke-RestMethod -Method Get -Uri $uri -Headers $headers -TimeoutSec 20
    Write-Host ('Stripe read test passed. Existing completed sessions found: ' + @($test.data).Count) -ForegroundColor Green
} catch {
    Write-Host 'Stripe read test failed. Confirm the restricted key has Checkout Sessions READ permission.' -ForegroundColor Red
    throw
}

$root='F:\Documents\Ultron\ULTRON_CURRENT\src'
$python='C:\Users\Riley\AppData\Local\Programs\Python\Python313\pythonw.exe'
Get-CimInstance Win32_Process |
  Where-Object { $_.CommandLine -like '*ULTRON_STRIPE_DIRECT_SALES_WATCHER_WINDOWS.py*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Process -FilePath $python -ArgumentList @((Join-Path $root 'ULTRON_STRIPE_DIRECT_SALES_WATCHER_WINDOWS.py')) -WindowStyle Hidden
Write-Host 'ULTRON Stripe sales watcher is running hidden.' -ForegroundColor Green