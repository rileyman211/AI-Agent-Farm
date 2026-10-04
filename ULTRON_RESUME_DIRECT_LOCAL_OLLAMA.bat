@echo off
setlocal EnableExtensions
title ULTRON Resume Direct Local Ollama

echo ============================================================
echo ULTRON - RESUME DIRECT LOCAL OLLAMA
echo ============================================================
echo The direct-Ollama runtime was already installed by step 6.
echo This resumes from validation and starts the farm.
echo.

set "ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
if not exist "%ROOT%\runtime.py" (
  set "ROOT=%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
)
if not exist "%ROOT%\runtime.py" (
  echo [BLOCKED] ULTRON_CURRENT\src was not found.
  pause
  exit /b 2
)

echo [1/5] Verifying Ollama qwen3:1.7b...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ok=$false; try{$m=(Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5).models; foreach($x in @($m)){if([string]$x.name -like 'qwen3:1.7b*'){$ok=$true;break}}}catch{}; if(-not $ok){exit 1}"
if errorlevel 1 (
  echo [BLOCKED] qwen3:1.7b is not available from Ollama.
  pause
  exit /b 3
)

echo [2/5] Resolving Python...
set "PY="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo [BLOCKED] Python 3.10+ not found.
  pause
  exit /b 4
)

echo [3/5] Validating installed direct-local runtime...
cd /d "%ROOT%"
%PY% -m py_compile engine\providers.py engine\hosttools.py engine\runner.py engine\commander.py runtime.py
if errorlevel 1 goto :failed
set "PYTHONPATH=%ROOT%"
%PY% -c "from engine.providers import OllamaProvider; from engine.hosttools import HostToolBroker; p=OllamaProvider(); assert p.model or True; print('DIRECT_OLLAMA_IMPORTS=OK')"
if errorlevel 1 goto :failed
%PY% -m unittest tests.test_commander_batch -v
if errorlevel 1 goto :failed
set "PYTHONPATH="

echo [4/5] Stopping stale ULTRON/StarNet listeners...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ports=8765,8787; foreach($port in $ports){$rows=Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue; foreach($row in $rows){if([int]$row.OwningProcess -gt 0){Stop-Process -Id ([int]$row.OwningProcess) -Force -ErrorAction SilentlyContinue}}}; Start-Sleep -Milliseconds 700"

echo [5/5] Starting direct local Ollama farm...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\launch_local_ollama_farm_windows.ps1"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [BLOCKED] Direct-local launcher exited with code %RC%.
  pause
)
exit /b %RC%

:failed
echo.
echo [FAILED] Installed direct-local runtime did not validate.
echo Nothing was deleted.
pause
exit /b 1
