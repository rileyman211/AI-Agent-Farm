@echo off
setlocal EnableExtensions
title ULTRON Local Cash Queue Fix

echo ============================================================
echo ULTRON - LOCAL CASH QUEUE RELIABILITY FIX
echo ============================================================
echo Commander planning becomes deterministic inside ULTRON.
echo Real worker jobs still use StarNet + Ollama.
echo Local inference is serialized to one job at a time.
echo No OpenRouter credits or API key are required.
echo.

set "ROOT="
if exist "F:\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT if exist "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT (
  echo [BLOCKED] Could not find ULTRON_CURRENT\src.
  pause
  exit /b 2
)

echo [1/7] Verifying qwen3:1.7b is available...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ok=$false; try{$m=(Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3).models; foreach($x in @($m)){ if([string]$x.name -like 'qwen3:1.7b*'){ $ok=$true; break } }}catch{}; if(-not $ok){exit 1}"
if errorlevel 1 (
  echo [BLOCKED] Ollama is not serving qwen3:1.7b.
  pause
  exit /b 3
)

echo [2/7] Stopping stale ULTRON and StarNet listeners...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ports=8765,8787; foreach($port in $ports){$rows=Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue; foreach($row in $rows){if([int]$row.OwningProcess -gt 0){Write-Host ('      stopping PID '+$row.OwningProcess+' on port '+$port); Stop-Process -Id ([int]$row.OwningProcess) -Force -ErrorAction SilentlyContinue}}}; Start-Sleep -Milliseconds 900"
if errorlevel 1 goto :failed

set "TMPCMD=%TEMP%\ultron_commander_local_fix.py"
set "TMPPS=%TEMP%\ultron_live_local_fix.ps1"
del /q "%TMPCMD%" "%TMPPS%" >nul 2>nul

echo [3/7] Downloading the exact current GitHub fix...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$h=@{'Cache-Control'='no-cache';'Pragma'='no-cache'}; $b=Invoke-RestMethod -Headers $h 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'; $sha=$b.commit.sha; if(-not $sha){throw 'No GitHub main SHA'}; $base='https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/'+$sha; Invoke-WebRequest -UseBasicParsing -Headers $h ($base+'/engine/commander.py?sha='+$sha) -OutFile '%TMPCMD%'; Invoke-WebRequest -UseBasicParsing -Headers $h ($base+'/launch_price_marketing_farm_windows.ps1?sha='+$sha) -OutFile '%TMPPS%'; Write-Host ('      GitHub main: '+$sha)"
if errorlevel 1 goto :failed

echo [4/7] Verifying deterministic Commander + serialized local inference...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$c=[IO.File]::ReadAllText('%TMPCMD%'); $l=[IO.File]::ReadAllText('%TMPPS%'); if(-not $c.Contains('ULTRON_COMMANDER_DETERMINISTIC')){exit 1}; if(-not $l.Contains('ULTRON_COMMANDER_DETERMINISTIC = ""1""')){exit 1}; if(-not $l.Contains('ULTRON_AUTOMATION_CONCURRENCY = ""1""')){exit 1}; if(-not $l.Contains('STARNET_V1_MAX_CONCURRENT = ""1""')){exit 1}"
if errorlevel 1 goto :badbuild

echo [5/7] Installing fixed Commander and launcher...
if not exist "%ROOT%\engine" mkdir "%ROOT%\engine"
copy /y "%TMPCMD%" "%ROOT%\engine\commander.py" >nul
if errorlevel 1 goto :failed
copy /y "%TMPPS%" "%ROOT%\launch_price_marketing_farm_windows.ps1" >nul
if errorlevel 1 goto :failed
del /q "%TMPCMD%" "%TMPPS%" >nul 2>nul

echo [6/7] Running local Commander regression...
cd /d "%ROOT%"
set "PY="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto :failed
%PY% -m py_compile engine\commander.py
if errorlevel 1 goto :failed
%PY% -m unittest tests.test_commander_batch -v
if errorlevel 1 goto :failed

echo [7/7] Starting ULTRON in local StarNet/Ollama mode...
echo.
echo Expected behavior:
echo   PLAN + RUN THE FARM queues jobs immediately.
echo   Commander does NOT make a StarNet model call.
echo   Worker jobs execute one at a time.
echo.
call "%ROOT%\ULTRON_LIVE_WINDOWS.bat"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [BLOCKED] Live start exited with code %RC%.
  pause
)
exit /b %RC%

:badbuild
echo [BLOCKED] GitHub main does not contain the complete local cash queue fix.
goto :failed

:failed
echo.
echo [FAILED] Local cash queue repair did not complete.
echo Your Ollama model, StarNet workspace, and ULTRON state were preserved.
pause
exit /b 1
