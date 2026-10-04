@echo off
setlocal EnableExtensions
title ULTRON Force Local Ollama Farm

echo ============================================================
echo ULTRON - FORCE LOCAL OLLAMA FARM
echo ============================================================
echo This removes OpenRouter from the ULTRON farm path by pinning
echo ORACLE / VECTOR / FORGE / WATCHDOG / SHIPPING to:
echo     provider = ollama
echo     model    = qwen3:1.7b
echo Existing StarNet save/roster files are backed up first.
echo.

set "ROOT="
if exist "F:\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT if exist "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT (
  echo [BLOCKED] Could not find ULTRON_CURRENT\src.
  pause
  exit /b 2
)

echo [1/7] Verifying qwen3:1.7b is actually available from Ollama...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ok=$false; try{$m=(Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3).models; $ok=($m | Where-Object { $_.name -like 'qwen3:1.7b*' }).Count -gt 0}catch{}; if(-not $ok){exit 1}"
if errorlevel 1 (
  echo [BLOCKED] Ollama is not currently serving qwen3:1.7b.
  echo Run ULTRON_FAST_LOCAL_BRAIN_WINDOWS_V2.bat first.
  pause
  exit /b 3
)

echo [2/7] Stopping stale ULTRON and StarNet listeners...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ports=8765,8787; foreach($port in $ports){$rows=Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue; foreach($row in $rows){if([int]$row.OwningProcess -gt 0){Write-Host ('      stopping PID '+$row.OwningProcess+' on port '+$port); Stop-Process -Id ([int]$row.OwningProcess) -Force -ErrorAction SilentlyContinue}}}; Start-Sleep -Milliseconds 900"
if errorlevel 1 goto :failed

set "TMPPY=%TEMP%\configure_starnet_ollama_farm.py"
set "TMPPS=%TEMP%\launch_price_marketing_farm_windows.ps1"
del /q "%TMPPY%" >nul 2>nul
del /q "%TMPPS%" >nul 2>nul

echo [3/7] Downloading current local-farm configurator and live launcher...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$h=@{'Cache-Control'='no-cache';'Pragma'='no-cache'}; $b=Invoke-RestMethod -Headers $h 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'; $sha=$b.commit.sha; if(-not $sha){throw 'No GitHub main SHA'}; $base='https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/'+$sha; Invoke-WebRequest -UseBasicParsing -Headers $h ($base+'/tools/configure_starnet_ollama_farm.py?sha='+$sha) -OutFile '%TMPPY%'; Invoke-WebRequest -UseBasicParsing -Headers $h ($base+'/launch_price_marketing_farm_windows.ps1?sha='+$sha) -OutFile '%TMPPS%'; Write-Host ('      GitHub main: '+$sha)"
if errorlevel 1 goto :failed

echo [4/7] Resolving Python...
set "PY="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo [BLOCKED] Python 3.10+ was not found.
  pause
  exit /b 4
)

echo [5/7] Pinning the StarNet roster and station save to local Ollama...
%PY% "%TMPPY%"
if errorlevel 1 goto :failed

echo [6/7] Installing the repaired live launcher...
findstr /C:"STARNET_AGENT_ORACLE" "%TMPPS%" >nul
if errorlevel 1 goto :badbuild
findstr /C:"authenticated /v1 bridge" "%TMPPS%" >nul
if errorlevel 1 goto :badbuild
copy /y "%TMPPS%" "%ROOT%\launch_price_marketing_farm_windows.ps1" >nul
if errorlevel 1 goto :failed
del /q "%TMPPY%" >nul 2>nul
del /q "%TMPPS%" >nul 2>nul

echo [7/7] Starting StarNet + ULTRON in local Ollama mode...
echo.
call "%ROOT%\ULTRON_LIVE_WINDOWS.bat"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [BLOCKED] Local farm launch exited with code %RC%.
  echo Read the final error above.
  pause
)
exit /b %RC%

:badbuild
echo [BLOCKED] GitHub launcher does not contain the complete local-Ollama farm fix.
goto :failed

:failed
echo.
echo [FAILED] Local Ollama farm reset did not complete.
echo Original StarNet state remains backed up when migration began.
pause
exit /b 1
