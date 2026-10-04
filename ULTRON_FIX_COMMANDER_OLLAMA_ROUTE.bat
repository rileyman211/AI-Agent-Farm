@echo off
setlocal EnableExtensions
title ULTRON Commander Ollama Route Fix

echo ============================================================
echo ULTRON - COMMANDER LOCAL OLLAMA ROUTE FIX
echo ============================================================
echo Fixes the remaining path where Commander used generic
echo starnet-agent and StarNet fell back to OpenRouter.
echo Keeps Ollama models, StarNet workspace, and ULTRON state.
echo.

set "ROOT="
if exist "F:\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT if exist "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT (
  echo [BLOCKED] Could not find ULTRON_CURRENT\src.
  pause
  exit /b 2
)

echo [1/7] Verifying local qwen3:1.7b...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ok=$false; try{$m=(Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3).models; $ok=@($m | Where-Object { $_.name -like 'qwen3:1.7b*' }).Count -gt 0}catch{}; if(-not $ok){exit 1}"
if errorlevel 1 (
  echo [BLOCKED] Ollama is not serving qwen3:1.7b.
  pause
  exit /b 3
)

echo [2/7] Stopping stale ULTRON and StarNet listeners...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ports=8765,8787; foreach($port in $ports){$rows=Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue; foreach($row in $rows){if([int]$row.OwningProcess -gt 0){Write-Host ('      stopping PID '+$row.OwningProcess+' on port '+$port); Stop-Process -Id ([int]$row.OwningProcess) -Force -ErrorAction SilentlyContinue}}}; Start-Sleep -Milliseconds 900"
if errorlevel 1 goto :failed

set "TMPPROV=%TEMP%\ultron_providers_commander_fix.py"
set "TMPPS=%TEMP%\ultron_live_commander_fix.ps1"
set "TMPCFG=%TEMP%\ultron_starnet_ollama_config.py"
del /q "%TMPPROV%" "%TMPPS%" "%TMPCFG%" >nul 2>nul

echo [3/7] Downloading exact current GitHub fixes...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$h=@{'Cache-Control'='no-cache';'Pragma'='no-cache'}; $b=Invoke-RestMethod -Headers $h 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'; $sha=$b.commit.sha; if(-not $sha){throw 'No GitHub main SHA'}; $base='https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/'+$sha; Invoke-WebRequest -UseBasicParsing -Headers $h ($base+'/engine/providers.py?sha='+$sha) -OutFile '%TMPPROV%'; Invoke-WebRequest -UseBasicParsing -Headers $h ($base+'/launch_price_marketing_farm_windows.ps1?sha='+$sha) -OutFile '%TMPPS%'; Invoke-WebRequest -UseBasicParsing -Headers $h ($base+'/tools/configure_starnet_ollama_farm.py?sha='+$sha) -OutFile '%TMPCFG%'; Write-Host ('      GitHub main: '+$sha)"
if errorlevel 1 goto :failed

echo [4/7] Verifying the Commander-specific fix is in the downloaded code...
findstr /C:"context.get('agent_id') or context.get('agent')" "%TMPPROV%" >nul
if errorlevel 1 goto :badbuild
findstr /C:"STARNET_AGENT_COMMANDER" "%TMPPROV%" >nul
if errorlevel 1 goto :badbuild
findstr /C:"STARNET_AGENT_COMMANDER = ""VECTOR""" "%TMPPS%" >nul
if errorlevel 1 goto :badbuild

echo [5/7] Re-pinning StarNet station state to Ollama and installing fixed files...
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

%PY% "%TMPCFG%"
if errorlevel 1 goto :failed

if not exist "%ROOT%\engine" mkdir "%ROOT%\engine"
copy /y "%TMPPROV%" "%ROOT%\engine\providers.py" >nul
if errorlevel 1 goto :failed
copy /y "%TMPPS%" "%ROOT%\launch_price_marketing_farm_windows.ps1" >nul
if errorlevel 1 goto :failed

echo [6/7] Running local Commander routing regression...
cd /d "%ROOT%"
set "STARNET_API_KEY=0123456789abcdef0123456789abcdef"
set "STARNET_AGENT_VECTOR=VECTOR"
set "STARNET_AGENT_COMMANDER=VECTOR"
%PY% -c "from engine.providers import StarNetProvider; p=StarNetProvider(); assert p._target_model('commander')=='VECTOR', p._target_model('commander'); print('COMMANDER_ROUTE=VECTOR')"
if errorlevel 1 goto :failed

set "STARNET_API_KEY="
set "STARNET_AGENT_VECTOR="
set "STARNET_AGENT_COMMANDER="
del /q "%TMPPROV%" "%TMPPS%" "%TMPCFG%" >nul 2>nul

echo [7/7] Starting local StarNet + ULTRON...
echo Commander will now target VECTOR, which is pinned to ollama/qwen3:1.7b.
echo.
call "%ROOT%\ULTRON_LIVE_WINDOWS.bat"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [BLOCKED] ULTRON live launch exited with code %RC%.
  pause
)
exit /b %RC%

:badbuild
echo [BLOCKED] GitHub main does not contain all Commander-local routing signatures yet.
goto :failed

:failed
echo.
echo [FAILED] Commander Ollama routing repair did not complete.
echo Ollama models and StarNet workspace were not deleted.
pause
exit /b 1
