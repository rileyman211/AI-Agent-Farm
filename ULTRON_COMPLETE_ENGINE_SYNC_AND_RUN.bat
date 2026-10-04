@echo off
setlocal EnableExtensions
title ULTRON Complete Engine Sync + Direct Ollama

echo ============================================================
echo ULTRON - COMPLETE ENGINE SYNC + DIRECT OLLAMA
echo ============================================================
echo Repairs incomplete local application code WITHOUT replacing:
echo   data / databases / backups / user state / config / models
echo.
echo Then validates all engine modules and the real local Ollama JSON path.
echo.

set "ROOT="
if exist "F:\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT if exist "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT (
  echo [BLOCKED] Could not find ULTRON_CURRENT\src.
  pause
  exit /b 2
)

echo [1/8] Self-healing Ollama + qwen3:1.7b...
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
  echo [BLOCKED] Ollama is installed/open but ollama.exe could not be located.
  pause
  exit /b 3
)

taskkill /IM ollama.exe /F >nul 2>nul
start "OLLAMA LOCAL BRAIN" /min cmd /c "set OLLAMA_MODELS=%MODELROOT%&& set OLLAMA_KEEP_ALIVE=24h&& ^"%OLLAMA_EXE%^" serve"

set "OLLAMA_READY="
for /l %%N in (1,1,25) do (
  powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "try{$r=Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2; if($null -ne $r){exit 0}}catch{}; exit 1" >nul 2>nul
  if not errorlevel 1 (
    set "OLLAMA_READY=1"
    goto :ollama_api_ready
  )
  timeout /t 1 /nobreak >nul
)
:ollama_api_ready
if not defined OLLAMA_READY (
  echo [BLOCKED] Ollama local API did not start on 127.0.0.1:11434.
  pause
  exit /b 3
)

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ok=$false; try{$m=(Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5).models; foreach($x in @($m)){if([string]$x.name -like 'qwen3:1.7b*'){$ok=$true;break}}}catch{}; if(-not $ok){exit 1}" >nul 2>nul
if errorlevel 1 (
  echo       qwen3:1.7b not visible in this Ollama model store. Pulling it now...
  "%OLLAMA_EXE%" pull qwen3:1.7b
  if errorlevel 1 (
    echo [BLOCKED] qwen3:1.7b pull failed.
    pause
    exit /b 3
  )
)

echo       Warming qwen3:1.7b...
"%OLLAMA_EXE%" run qwen3:1.7b "Reply with exactly READY and nothing else." >nul
if errorlevel 1 (
  echo [BLOCKED] qwen3:1.7b warm-up failed.
  pause
  exit /b 3
)
echo       Ollama ready. Model store: %MODELROOT%

echo [2/8] Stopping stale ULTRON and StarNet listeners...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ports=8765,8787; foreach($port in $ports){$rows=Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue; foreach($row in $rows){if([int]$row.OwningProcess -gt 0){Write-Host ('      stopping PID '+$row.OwningProcess+' on port '+$port); Stop-Process -Id ([int]$row.OwningProcess) -Force -ErrorAction SilentlyContinue}}}; Start-Sleep -Milliseconds 800"
if errorlevel 1 goto :failed

echo [3/8] Resolving current GitHub main and engine manifest...
set "TMPROOT=%TEMP%\ultron_complete_engine_sync"
if exist "%TMPROOT%" rmdir /s /q "%TMPROOT%"
mkdir "%TMPROOT%\engine" >nul 2>nul

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$h=@{'Cache-Control'='no-cache';'Pragma'='no-cache'}; $b=Invoke-RestMethod -Headers $h 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'; $sha=$b.commit.sha; if(-not $sha){throw 'No GitHub main SHA'}; $t=Invoke-RestMethod -Headers $h ('https://api.github.com/repos/rileyman211/AI-Agent-Farm/git/trees/'+$sha+'?recursive=1'); $files=@($t.tree | Where-Object {$_.type -eq 'blob' -and $_.path -like 'engine/*.py'} | ForEach-Object {$_.path}); if($files.Count -lt 50){throw ('Engine manifest unexpectedly small: '+$files.Count)}; [IO.File]::WriteAllLines('%TMPROOT%\engine_manifest.txt',$files); [IO.File]::WriteAllText('%TMPROOT%\sha.txt',$sha); Write-Host ('      GitHub main: '+$sha); Write-Host ('      Engine modules: '+$files.Count)"
if errorlevel 1 goto :failed

echo [4/8] Downloading complete tracked engine code...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$sha=[IO.File]::ReadAllText('%TMPROOT%\sha.txt').Trim(); $h=@{'Cache-Control'='no-cache';'Pragma'='no-cache'}; $base='https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/'+$sha; $files=[IO.File]::ReadAllLines('%TMPROOT%\engine_manifest.txt'); foreach($f in $files){$name=[IO.Path]::GetFileName($f); Invoke-WebRequest -UseBasicParsing -Headers $h ($base+'/'+$f+'?sha='+$sha) -OutFile (Join-Path '%TMPROOT%\engine' $name)}; foreach($f in @('runtime.py','launch_local_ollama_farm_windows.ps1')){Invoke-WebRequest -UseBasicParsing -Headers $h ($base+'/'+$f+'?sha='+$sha) -OutFile (Join-Path '%TMPROOT%' $f)}"
if errorlevel 1 goto :failed

if not exist "%TMPROOT%\engine\direct_sales.py" (
  echo [BLOCKED] GitHub sync did not contain engine\direct_sales.py.
  goto :failed
)

echo [5/8] Backing up current application code...
set "STAMP=%RANDOM%%RANDOM%"
set "BKP=%ROOT%\_engine_code_backup_%STAMP%"
mkdir "%BKP%\engine" >nul 2>nul
for %%F in ("%ROOT%\engine\*.py") do copy /y "%%~fF" "%BKP%\engine\%%~nxF" >nul
copy /y "%ROOT%\runtime.py" "%BKP%\runtime.py" >nul 2>nul
if exist "%ROOT%\launch_local_ollama_farm_windows.ps1" copy /y "%ROOT%\launch_local_ollama_farm_windows.ps1" "%BKP%\launch_local_ollama_farm_windows.ps1" >nul

echo [6/8] Installing complete engine code...
if not exist "%ROOT%\engine" mkdir "%ROOT%\engine"
for %%F in ("%TMPROOT%\engine\*.py") do copy /y "%%~fF" "%ROOT%\engine\%%~nxF" >nul
copy /y "%TMPROOT%\runtime.py" "%ROOT%\runtime.py" >nul
copy /y "%TMPROOT%\launch_local_ollama_farm_windows.ps1" "%ROOT%\launch_local_ollama_farm_windows.ps1" >nul
if errorlevel 1 goto :failed

echo [7/8] Running complete module + real Ollama JSON smoke tests...
cd /d "%ROOT%"
set "PY="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto :failed

%PY% -c "from pathlib import Path; import py_compile; files=list(Path('engine').glob('*.py')); [py_compile.compile(str(p),doraise=True) for p in files]; print('ENGINE_COMPILE_OK='+str(len(files)))"
if errorlevel 1 goto :failed

set "PYTHONPATH=%ROOT%"
%PY% -c "import importlib; from pathlib import Path; mods=['engine.'+p.stem for p in Path('engine').glob('*.py') if p.stem!='__init__']; [importlib.import_module(m) for m in mods]; from engine.direct_sales import DirectSaleIntakeRouter; print('ENGINE_IMPORTS_OK='+str(len(mods)))"
if errorlevel 1 goto :failed

set "OLLAMA_MODEL=qwen3:1.7b"
set "OLLAMA_URL=http://127.0.0.1:11434/api/generate"
set "OLLAMA_TEMPERATURE=0.1"
set "OLLAMA_NUM_CTX=8192"
%PY% -c "import json; from engine.providers import OllamaProvider; r=OllamaProvider().generate('Return one JSON object with summary set to READY and writes set to an empty array. No other keys are required.'); p=json.loads(r.text); assert isinstance(p,dict); assert 'summary' in p; assert isinstance(p.get('writes',[]),list); print('OLLAMA_JSON_SMOKE=OK model='+r.metadata.get('model',''))"
if errorlevel 1 goto :failed
set "PYTHONPATH="

echo [8/8] Starting direct local farm...
echo.
echo Verified backup:
echo   %BKP%
echo.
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
echo [FAILED] Complete engine repair did not finish.
echo Your data, databases, backups, configs, and Ollama models were not deleted.
pause
exit /b 1
