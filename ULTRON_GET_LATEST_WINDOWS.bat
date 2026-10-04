@echo off
setlocal EnableExtensions DisableDelayedExpansion
title ULTRON Get Latest

echo ============================================================
echo ULTRON - GET LATEST FROM GITHUB
echo ============================================================
echo One canonical updater. No new version folder is required.
echo This preserves local state, validates Commander/LIVE MONEY,
echo rolls application files back if validation fails, and restarts ULTRON.
echo.

rem Resolve the real ULTRON install. Prefer the canonical ULTRON_CURRENT
rem stateful install, then a valid launcher folder, then the legacy v0.4 fallback.
rem Never let a later fallback overwrite an already selected active root.
set "INSTALL_ROOT="
set "LAUNCH_DIR=%~dp0"
if exist "F:\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" if exist "F:\Documents\Ultron\ULTRON_CURRENT\src\data" set "INSTALL_ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
echo %LAUNCH_DIR% | findstr /I /C:"\_update_backups\" /C:"\_safe_batch_requeue_backup_" >nul
if not defined INSTALL_ROOT if errorlevel 1 if exist "%~dp0runtime.py" if exist "%~dp0data" set "INSTALL_ROOT=%~dp0"
if not defined INSTALL_ROOT if exist "F:\Documents\Ultron\Ultron v v0.4\src\runtime.py" if exist "F:\Documents\Ultron\Ultron v v0.4\src\data" set "INSTALL_ROOT=F:\Documents\Ultron\Ultron v v0.4\src"
if not defined INSTALL_ROOT if exist "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" if exist "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src\data" set "INSTALL_ROOT=%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
if not defined INSTALL_ROOT if exist "%USERPROFILE%\Documents\Ultron\Ultron v v0.4\src\runtime.py" if exist "%USERPROFILE%\Documents\Ultron\Ultron v v0.4\src\data" set "INSTALL_ROOT=%USERPROFILE%\Documents\Ultron\Ultron v v0.4\src"

if not defined INSTALL_ROOT (
  echo [FAILED] Could not locate the active ULTRON install.
  echo Expected runtime.py in this folder or a known Documents\Ultron install.
  echo No files were changed.
  pause
  exit /b 3
)

rem Normalize a trailing slash. The actual root is transferred through the
rem process environment instead of a quoted native argument, avoiding the
rem Windows quoting corruption seen in the field.
if "%INSTALL_ROOT:~-1%"=="\" set "INSTALL_ROOT=%INSTALL_ROOT:~0,-1%"
set "ULTRON_INSTALL_ROOT=%INSTALL_ROOT%"

echo [TARGET] %INSTALL_ROOT%
echo.

set "UPDATER=%TEMP%\ULTRON_GET_LATEST_WINDOWS.ps1"
del /q "%UPDATER%" >nul 2>nul

echo [BOOTSTRAP] Resolving current GitHub main commit and fetching its updater...
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $h=@{'Cache-Control'='no-cache';'Pragma'='no-cache';'User-Agent'='ULTRON-Updater'}; function R($u){$last=$null; 1..4|%%{try{return Invoke-RestMethod -UseBasicParsing -Headers $h -Uri $u}catch{$last=$_; Start-Sleep -Seconds $_}}; throw $last}; $b=R 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'; $sha=$b.commit.sha; if(-not $sha){throw 'No GitHub head SHA returned'}; $raw=('https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/'+$sha+'/ULTRON_GET_LATEST_WINDOWS.ps1?sha='+$sha); $ok=$false; 1..4|%%{try{Invoke-WebRequest -UseBasicParsing -Headers $h -Uri $raw -OutFile '%UPDATER%'; $ok=$true; break}catch{Start-Sleep -Seconds $_}}; if(-not $ok){$c=R ('https://api.github.com/repos/rileyman211/AI-Agent-Farm/contents/ULTRON_GET_LATEST_WINDOWS.ps1?ref='+$sha); [IO.File]::WriteAllBytes('%UPDATER%',[Convert]::FromBase64String(($c.content -replace '\s','')))}; Write-Host ('      GitHub main: '+$sha)"
if errorlevel 1 (
  echo.
  echo [FAILED] Could not resolve/download the current updater.
  pause
  exit /b 1
)

findstr /C:"Resolve-SafeInstallRoot" "%UPDATER%" >nul
if errorlevel 1 (
  echo.
  echo [FAILED] Downloaded updater did not pass the bootstrap sanity check.
  del /q "%UPDATER%" >nul 2>nul
  pause
  exit /b 2
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%UPDATER%"
set "EXITCODE=%ERRORLEVEL%"

del /q "%UPDATER%" >nul 2>nul

if not "%EXITCODE%"=="0" (
  echo.
  echo [FAILED] ULTRON update did not complete.
  echo Your previous application files were preserved/restored when possible.
  pause
  exit /b %EXITCODE%
)

echo.
echo [SUCCESS] Latest ULTRON validated and restart requested.
echo Future updates: use only ULTRON_GET_LATEST_WINDOWS.bat.
timeout /t 2 /nobreak >nul
exit /b 0
