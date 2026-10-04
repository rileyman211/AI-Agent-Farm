@echo off
setlocal EnableExtensions
title ULTRON Direct Local Ollama Repair + Run

echo ============================================================
echo ULTRON - DIRECT LOCAL OLLAMA REPAIR + RUN
echo ============================================================
echo Fixes the current worker failures by:
echo   - bypassing StarNet for worker inference
echo   - using Ollama qwen3:1.7b directly
echo   - forcing Ollama JSON output mode
echo   - enabling bounded read-only public web research
echo   - running only one local model job at a time
echo.

set "ROOT="
if exist "F:\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT if exist "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT (
  echo [BLOCKED] Could not find ULTRON_CURRENT\src.
  pause
  exit /b 2
)

echo [1/8] Verifying Ollama and qwen3:1.7b...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ok=$false; try{$m=(Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5).models; foreach($x in @($m)){if([string]$x.name -like 'qwen3:1.7b*'){$ok=$true;break}}}catch{}; if(-not $ok){exit 1}"
if errorlevel 1 (
  echo [BLOCKED] qwen3:1.7b is not currently available from Ollama.
  echo Start Ollama and confirm the model is installed, then run this again.
  pause
  exit /b 3
)

echo [2/8] Stopping stale ULTRON and StarNet listeners...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ports=8765,8787; foreach($port in $ports){$rows=Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue; foreach($row in $rows){if([int]$row.OwningProcess -gt 0){Write-Host ('      stopping PID '+$row.OwningProcess+' on port '+$port); Stop-Process -Id ([int]$row.OwningProcess) -Force -ErrorAction SilentlyContinue}}}; Start-Sleep -Milliseconds 900"
if errorlevel 1 goto :failed

set "TMPDIR=%TEMP%\ultron_direct_ollama_fix"
if exist "%TMPDIR%" rmdir /s /q "%TMPDIR%"
mkdir "%TMPDIR%\engine" >nul 2>nul

echo [3/8] Downloading exact current GitHub files...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$h=@{'Cache-Control'='no-cache';'Pragma'='no-cache'}; $b=Invoke-RestMethod -Headers $h 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'; $sha=$b.commit.sha; if(-not $sha){throw 'No GitHub main SHA'}; $base='https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/'+$sha; $files=@('engine/providers.py','engine/hosttools.py','engine/runner.py','engine/commander.py','runtime.py','launch_local_ollama_farm_windows.ps1','tests/test_local_ollama_reliability.py'); foreach($f in $files){$dst=Join-Path '%TMPDIR%' ($f -replace '/','\'); $dir=Split-Path $dst -Parent; $null=New-Item -ItemType Directory -Force -Path $dir; Invoke-WebRequest -UseBasicParsing -Headers $h ($base+'/'+$f+'?sha='+$sha) -OutFile $dst}; Write-Host ('      GitHub main: '+$sha)"
if errorlevel 1 goto :failed

echo [4/8] Verifying downloaded fix signatures...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$p=[IO.File]::ReadAllText('%TMPDIR%\engine\providers.py'); $h=[IO.File]::ReadAllText('%TMPDIR%\engine\hosttools.py'); $r=[IO.File]::ReadAllText('%TMPDIR%\runtime.py'); $l=[IO.File]::ReadAllText('%TMPDIR%\launch_local_ollama_farm_windows.ps1'); if(-not $p.Contains('format')){exit 1}; if(-not $h.Contains('web.search')){exit 1}; if(-not $r.Contains('LOCAL_WEB_RESEARCH')){exit 1}; if(-not $l.Contains('ULTRON_MODE')){exit 1}; if(-not $l.Contains('ollama')){exit 1}"
if errorlevel 1 goto :badbuild

echo [5/8] Backing up files being replaced...
set "STAMP=%RANDOM%%RANDOM%"
set "BKP=%ROOT%\_direct_ollama_backup_%STAMP%"
mkdir "%BKP%\engine" >nul 2>nul
for %%F in (providers.py hosttools.py runner.py commander.py) do if exist "%ROOT%\engine\%%F" copy /y "%ROOT%\engine\%%F" "%BKP%\engine\%%F" >nul
if exist "%ROOT%\runtime.py" copy /y "%ROOT%\runtime.py" "%BKP%\runtime.py" >nul
if exist "%ROOT%\launch_local_ollama_farm_windows.ps1" copy /y "%ROOT%\launch_local_ollama_farm_windows.ps1" "%BKP%\launch_local_ollama_farm_windows.ps1" >nul

echo [6/8] Installing direct-local runtime files...
copy /y "%TMPDIR%\engine\providers.py" "%ROOT%\engine\providers.py" >nul
copy /y "%TMPDIR%\engine\hosttools.py" "%ROOT%\engine\hosttools.py" >nul
copy /y "%TMPDIR%\engine\runner.py" "%ROOT%\engine\runner.py" >nul
copy /y "%TMPDIR%\engine\commander.py" "%ROOT%\engine\commander.py" >nul
copy /y "%TMPDIR%\runtime.py" "%ROOT%\runtime.py" >nul
copy /y "%TMPDIR%\launch_local_ollama_farm_windows.ps1" "%ROOT%\launch_local_ollama_farm_windows.ps1" >nul
if errorlevel 1 goto :failed

echo [7/8] Running local compile/regression checks...
cd /d "%ROOT%"
set "PY="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY goto :failed
%PY% -m py_compile engine\providers.py engine\hosttools.py engine\runner.py engine\commander.py runtime.py
if errorlevel 1 goto :failed
set "PYTHONPATH=%ROOT%"
%PY% "%TMPDIR%\tests\test_local_ollama_reliability.py"
if errorlevel 1 goto :failed
set "PYTHONPATH="
%PY% -m unittest tests.test_commander_batch -v
if errorlevel 1 goto :failed

echo [8/8] Starting direct local Ollama farm...
echo.
echo Backup of replaced files:
echo   %BKP%
echo.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\launch_local_ollama_farm_windows.ps1"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [BLOCKED] Direct local launch exited with code %RC%.
  pause
)
exit /b %RC%

:badbuild
echo [BLOCKED] GitHub main did not contain the complete direct-local fix.
goto :failed

:failed
echo.
echo [FAILED] Direct local Ollama repair did not complete.
echo Existing ULTRON state was not deleted.
pause
exit /b 1
