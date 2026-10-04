@echo off
setlocal EnableExtensions
title ULTRON v0.50 Repair + Update + Live Start

echo ============================================================
echo ULTRON v0.50 - REPAIR + GET LATEST + VALIDATE + LIVE START
echo ============================================================
echo This launcher repairs the known Windows startup issues,
echo updates from GitHub, validates the repaired build, then starts
echo StarNet + ULTRON. Local state is preserved by the updater.
echo.

set "ROOT="
if exist "F:\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT if exist "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT if exist "%~dp0runtime.py" set "ROOT=%~dp0"
if not defined ROOT (
  echo [BLOCKED] Could not locate ULTRON_CURRENT\src.
  echo No files were changed.
  pause
  exit /b 3
)
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
echo [TARGET] %ROOT%
echo.

set "UPDATER=%TEMP%\ULTRON_GET_LATEST_WINDOWS.ps1"
del /q "%UPDATER%" >nul 2>nul

echo [1/6] Downloading the exact current GitHub updater...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$h=@{'Cache-Control'='no-cache';'Pragma'='no-cache'}; $b=Invoke-RestMethod -Headers $h 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'; $sha=$b.commit.sha; if(-not $sha){throw 'No GitHub head SHA returned'}; $u=('https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/'+$sha+'/ULTRON_GET_LATEST_WINDOWS.ps1?sha='+$sha); Invoke-WebRequest -UseBasicParsing -Headers $h $u -OutFile '%UPDATER%'; Write-Host ('      GitHub main: '+$sha)"
if errorlevel 1 goto :failed

echo [2/6] Updating application code with rollback protection...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%UPDATER%" -InstallRoot "%ROOT%" -NoStart
if errorlevel 1 goto :failed
del /q "%UPDATER%" >nul 2>nul

echo [3/6] Repairing Windows JSON encoding compatibility...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$p=Join-Path '%ROOT%' 'config\connectors.json'; if(Test-Path -LiteralPath $p){$t=[IO.File]::ReadAllText($p); $e=New-Object Text.UTF8Encoding($false); [IO.File]::WriteAllText($p,$t,$e); Write-Host '      connectors.json normalized to UTF-8 without BOM'}"
if errorlevel 1 goto :failed

echo [4/6] Resolving Python...
cd /d "%ROOT%"
call "%ROOT%\ULTRON_PYTHON_WINDOWS.bat"
if errorlevel 1 goto :failed

echo [5/6] Running startup regression checks...
%PYTHON_CMD% -m py_compile engine\connectors.py engine\content.py runtime.py
if errorlevel 1 goto :failed
%PYTHON_CMD% -m unittest tests.test_content_seed_compat tests.test_commander_batch -v
if errorlevel 1 goto :failed

echo [6/6] Starting live ULTRON...
echo.
call "%ROOT%\ULTRON_LIVE_WINDOWS.bat"
set "EXITCODE=%ERRORLEVEL%"
if not "%EXITCODE%"=="0" goto :failedcode
exit /b 0

:failed
set "EXITCODE=%ERRORLEVEL%"
if "%EXITCODE%"=="0" set "EXITCODE=1"
:failedcode
echo.
echo ============================================================
echo [BLOCKED] ULTRON repair/start stopped with code %EXITCODE%.
echo The exact error is above. The window will remain open.
echo ============================================================
pause
exit /b %EXITCODE%
