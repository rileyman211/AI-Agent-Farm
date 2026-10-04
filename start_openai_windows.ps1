Set-Location $PSScriptRoot
$env:ULTRON_MODE = "openai"
$model = Read-Host "OpenAI model [gpt-5.6]"
if ([string]::IsNullOrWhiteSpace($model)) { $model = "gpt-5.6" }
$env:OPENAI_MODEL = $model
$secure = Read-Host "OpenAI API key (not saved to disk)" -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
  $env:OPENAI_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
} finally {
  [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
}
Start-Process "http://127.0.0.1:8765"
try {
  if (Get-Command py -ErrorAction SilentlyContinue) { py runtime.py }
  else { python runtime.py }
} finally {
  Remove-Item Env:OPENAI_API_KEY -ErrorAction SilentlyContinue
}