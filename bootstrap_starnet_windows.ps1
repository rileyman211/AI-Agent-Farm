$ErrorActionPreference = "Stop"
$dest = Join-Path $HOME "Documents\starnet-replica"

Write-Host "== StarNet source bootstrap ==" -ForegroundColor Green

function Need($name) {
  if (-not (Get-Command $name -ErrorAction SilentlyContinue)) {
    Write-Host "Missing: $name" -ForegroundColor Yellow
    return $true
  }
  return $false
}

$missing = $false
if (Need "git") { $missing = $true }
if (Need "node") { $missing = $true }
if ($missing) {
  Write-Host "Install Git and Node.js 22, then run this script again." -ForegroundColor Yellow
  Write-Host "You can also use the signed StarNet desktop installer first and return to source customization later."
  exit 1
}

Write-Host "Git:  $((git --version) -join ' ')"
Write-Host "Node: $((node --version) -join ' ')"

if (-not (Test-Path $dest)) {
  git clone https://github.com/androoAGI/starnet.git $dest
}
Set-Location $dest

Write-Host "Installing source dependencies..." -ForegroundColor Green
if (Test-Path "package-lock.json") { npm ci } else { npm install }

Write-Host "Starting StarNet local runtime at http://localhost:8787" -ForegroundColor Green
Write-Host "Keep this PowerShell window open. Press Ctrl+C to stop."
npm start