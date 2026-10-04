@echo off
setlocal EnableExtensions
title ULTRON Resume After Font Fix

echo ============================================================
echo ULTRON - RESUME AFTER MEDIA FONT FIX
echo ============================================================
echo The full engine sync already completed.
echo This installs the safe font fallback, reruns imports and
echo the real Ollama JSON smoke test, then launches ULTRON.
echo.

set "ROOT="
if exist "F:\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT if exist "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT (
  echo [BLOCKED] Could not find ULTRON_CURRENT\src.
  pause
  exit /b 2
)

echo [1/6] Self-healing Ollama model store...
set "MODELROOT=F:\Documents\Ultron\ollama-models"
if not exist "F:\Documents\Ultron" set "MODELROOT=%USERPROFILE%\Documents\Ultron\ollama-models"
if not exist "%MODELROOT%" mkdir "%MODELROOT%" >nul 2>nul
set "OLLAMA_MODELS=%MODELROOT%"
set "OLLAMA_KEEP_ALIVE=24h"
setx OLLAMA_MODELS "%MODELROOT%" >nul 2>nul

set "OLLAMA_EXE="
for /f "delims=" %%I in ('where ollama.exe 2^>nul') do if not defined OLLAMA_EXE set "OLLAMA_EXE=%%I"
if not defined OLLAMA_EXE if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not defined OLLAMA_EXE if exist "%ProgramFiles%\Ollama\ollama.exe" set "OLLAMA_EXE=%ProgramFiles%\Ollama\ollama.exe"
if not defined OLLAMA_EXE (
  echo [BLOCKED] ollama.exe could not be located.
  pause
  exit /b 3
)

taskkill /IM ollama.exe /F >nul 2>nul
start "OLLAMA LOCAL BRAIN" /min cmd /c "set OLLAMA_MODELS=%MODELROOT%&& set OLLAMA_KEEP_ALIVE=24h&& ^"%OLLAMA_EXE%^" serve"

set "READY="
for /l %%N in (1,1,25) do (
  powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "try{$r=Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2; if($null -ne $r){exit 0}}catch{}; exit 1" >nul 2>nul
  if not errorlevel 1 (
    set "READY=1"
    goto :ollama_ready
  )
  timeout /t 1 /nobreak >nul
)
:ollama_ready
if not defined READY (
  echo [BLOCKED] Ollama API did not start.
  pause
  exit /b 3
)

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ok=$false; try{$m=(Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5).models; foreach($x in @($m)){if([string]$x.name -like 'qwen3:1.7b*'){$ok=$true;break}}}catch{}; if(-not $ok){exit 1}" >nul 2>nul
if errorlevel 1 (
  "%OLLAMA_EXE%" pull qwen3:1.7b
  if errorlevel 1 goto :failed
)

echo [2/6] Downloading media renderer fallback fix...
set "TMPFILE=%TEMP%\ultron_photo_renderer_fixed.py"
del /q "%TMPFILE%" >nul 2>nul
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$h=@{'Cache-Control'='no-cache';'Pragma'='no-cache'}; $b=Invoke-RestMethod -Headers $h 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'; $sha=$b.commit.sha; if(-not $sha){throw 'No GitHub main SHA'}; $u=('https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/'+$sha+'/engine/photo_renderer.py?sha='+$sha); Invoke-WebRequest -UseBasicParsing -Headers $h $u -OutFile '%TMPFILE%'; Write-Host ('      GitHub main: '+$sha)"
if errorlevel 1 goto :failed

echo [3/6] Installing safe font fallback...
copy /y "%ROOT%\engine\photo_renderer.py" "%ROOT%\engine\photo_renderer.py.pre-font-fix.bak" >nul 2>nul
copy /y "%TMPFILE%" "%ROOT%\engine\photo_renderer.py" >nul
if errorlevel 1 goto :failed
del /q "%TMPFILE%" >nul 2>nul

echo [4/6] Validating all engine imports...
cd /d "%ROOT%"
set "PY="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto :failed

set "PYTHONPATH=%ROOT%"
%PY% -c "import importlib; from pathlib import Path; mods=['engine.'+p.stem for p in Path('engine').glob('*.py') if p.stem!='__init__']; [importlib.import_module(m) for m in mods]; from engine.direct_sales import DirectSaleIntakeRouter; import engine.photo_renderer as pr; print('ENGINE_IMPORTS_OK='+str(len(mods))); print('MEDIA_FONT_REGULAR='+pr._MEDIA_REGULAR); print('MEDIA_FONT_BOLD='+pr._MEDIA_BOLD)"
if errorlevel 1 goto :failed

echo [5/6] Running real Ollama JSON smoke test...
set "OLLAMA_MODEL=qwen3:1.7b"
set "OLLAMA_URL=http://127.0.0.1:11434/api/generate"
set "OLLAMA_TEMPERATURE=0.1"
set "OLLAMA_NUM_CTX=8192"
%PY% -c "import json; from engine.providers import OllamaProvider; r=OllamaProvider().generate('Return one JSON object with summary set to READY and writes set to an empty array. No other keys are required.'); p=json.loads(r.text); assert isinstance(p,dict); assert 'summary' in p; assert isinstance(p.get('writes',[]),list); print('OLLAMA_JSON_SMOKE=OK model='+r.metadata.get('model',''))"
if errorlevel 1 goto :failed
set "PYTHONPATH="

echo [6/6] Starting direct local ULTRON...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\launch_local_ollama_farm_windows.ps1"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [BLOCKED] Direct local launcher exited with code %RC%.
  pause
)
exit /b %RC%

:failed
echo.
echo [FAILED] Resume validation did not complete.
echo No databases, state, configs, backups, or Ollama models were deleted.
pause
exit /b 1
