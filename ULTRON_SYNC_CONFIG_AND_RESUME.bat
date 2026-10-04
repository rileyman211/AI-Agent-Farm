@echo off
setlocal EnableExtensions
title ULTRON Sync Config + Resume Direct Ollama

echo ============================================================
echo ULTRON - SYNC CONFIG + RESUME DIRECT OLLAMA
echo ============================================================
echo Repairs the incomplete local config set.
echo Preserves config\connectors.json exactly.
echo Preserves all databases, data, backups, models, and user state.
echo.

set "ROOT="
if exist "F:\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT if exist "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT (
  echo [BLOCKED] Could not find ULTRON_CURRENT\src.
  pause
  exit /b 2
)

echo [1/7] Self-healing Ollama model store...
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

echo [2/7] Stopping stale ULTRON/StarNet listeners...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ports=8765,8787; foreach($port in $ports){$rows=Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue; foreach($row in $rows){if([int]$row.OwningProcess -gt 0){Stop-Process -Id ([int]$row.OwningProcess) -Force -ErrorAction SilentlyContinue}}}; Start-Sleep -Milliseconds 700"

echo [3/7] Downloading complete tracked config set from current GitHub main...
set "TMPROOT=%TEMP%\ultron_config_sync"
if exist "%TMPROOT%" rmdir /s /q "%TMPROOT%"
mkdir "%TMPROOT%\config\workflows" >nul 2>nul

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$h=@{'Cache-Control'='no-cache';'Pragma'='no-cache'}; $b=Invoke-RestMethod -Headers $h 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'; $sha=$b.commit.sha; if(-not $sha){throw 'No GitHub main SHA'}; $t=Invoke-RestMethod -Headers $h ('https://api.github.com/repos/rileyman211/AI-Agent-Farm/git/trees/'+$sha+'?recursive=1'); $files=@($t.tree | Where-Object {$_.type -eq 'blob' -and $_.path -like 'config/*'} | ForEach-Object {$_.path}); if($files.Count -lt 20){throw ('Config manifest unexpectedly small: '+$files.Count)}; [IO.File]::WriteAllLines('%TMPROOT%\config_manifest.txt',$files); [IO.File]::WriteAllText('%TMPROOT%\sha.txt',$sha); $base='https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/'+$sha; foreach($f in $files){if($f -eq 'config/connectors.json'){continue}; $dst=Join-Path '%TMPROOT%' ($f -replace '/','\'); $dir=Split-Path $dst -Parent; $null=New-Item -ItemType Directory -Force -Path $dir; Invoke-WebRequest -UseBasicParsing -Headers $h ($base+'/'+$f+'?sha='+$sha) -OutFile $dst}; Write-Host ('      GitHub main: '+$sha); Write-Host ('      Tracked configs: '+$files.Count); Write-Host '      connectors.json: PRESERVED LOCAL'"
if errorlevel 1 goto :failed

if not exist "%TMPROOT%\config\direct_sales.json" (
  echo [BLOCKED] direct_sales.json was not downloaded.
  goto :failed
)

echo [4/7] Backing up current config...
set "STAMP=%RANDOM%%RANDOM%"
set "BKP=%ROOT%\_config_backup_%STAMP%"
mkdir "%BKP%" >nul 2>nul
xcopy "%ROOT%\config" "%BKP%\config\" /E /I /H /Y >nul 2>nul

echo [5/7] Installing tracked configs while preserving connectors.json...
if not exist "%ROOT%\config\workflows" mkdir "%ROOT%\config\workflows"
for %%F in ("%TMPROOT%\config\*.json") do copy /y "%%~fF" "%ROOT%\config\%%~nxF" >nul
for %%F in ("%TMPROOT%\config\workflows\*.json") do copy /y "%%~fF" "%ROOT%\config\workflows\%%~nxF" >nul
if errorlevel 1 goto :failed

echo [6/7] Validating complete config + engine + Ollama path...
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
%PY% -c "from pathlib import Path; import json; files=list(Path('config').rglob('*.json')); bad=[]; [(json.loads(p.read_text(encoding='utf-8-sig')) if p.name=='connectors.json' else json.loads(p.read_text(encoding='utf-8'))) for p in files]; required=['config/direct_sales.json','config/payment_router.json','config/active_cash_offers.json','config/buyer_scout.json','config/workflow_packs.json','config/workflows/active_cash_buyer_scout.json']; missing=[p for p in required if not Path(p).is_file()]; assert not missing, missing; print('CONFIG_JSON_OK='+str(len(files))); print('CRITICAL_CONFIGS_OK='+str(len(required)))"
if errorlevel 1 goto :failed

%PY% -c "import importlib; from pathlib import Path; mods=['engine.'+p.stem for p in Path('engine').glob('*.py') if p.stem!='__init__']; [importlib.import_module(m) for m in mods]; print('ENGINE_IMPORTS_OK='+str(len(mods)))"
if errorlevel 1 goto :failed

set "OLLAMA_MODEL=qwen3:1.7b"
set "OLLAMA_URL=http://127.0.0.1:11434/api/generate"
set "OLLAMA_TEMPERATURE=0.1"
set "OLLAMA_NUM_CTX=8192"
%PY% -c "import json; from engine.providers import OllamaProvider; r=OllamaProvider().generate('Return one JSON object with summary set to READY and writes set to an empty array.'); p=json.loads(r.text); assert isinstance(p,dict) and 'summary' in p; print('OLLAMA_JSON_SMOKE=OK model='+r.metadata.get('model',''))"
if errorlevel 1 goto :failed
set "PYTHONPATH="

echo [7/7] Starting direct-local ULTRON...
echo.
echo Config backup:
echo   %BKP%
echo.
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
echo [FAILED] Config sync/resume did not complete.
echo Your databases, data, backups, Ollama models, and local connectors.json were preserved.
pause
exit /b 1
