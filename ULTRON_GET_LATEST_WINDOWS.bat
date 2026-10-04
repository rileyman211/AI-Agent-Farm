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

echo [BOOTSTRAP] Fetching resilient current updater from GitHub...
where curl.exe >nul 2>nul
if errorlevel 1 (
  echo [FAILED] Windows curl.exe is required for resilient bootstrap download.
  pause
  exit /b 1
)

curl.exe -L --fail --silent --show-error --retry 4 --retry-all-errors --retry-delay 1 --connect-timeout 15 --max-time 120 ^
  -H "Cache-Control: no-cache" -H "Pragma: no-cache" -H "User-Agent: ULTRON-Updater" ^
  "https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/main/ULTRON_GET_LATEST_WINDOWS.ps1" ^
  -o "%UPDATER%"

if errorlevel 1 (
  echo       Raw GitHub download failed. Trying GitHub Contents API fallback...
  del /q "%UPDATER%" >nul 2>nul
  curl.exe -L --fail --silent --show-error --retry 4 --retry-all-errors --retry-delay 1 --connect-timeout 15 --max-time 120 ^
    -H "Accept: application/vnd.github.raw+json" -H "Cache-Control: no-cache" -H "User-Agent: ULTRON-Updater" ^
    "https://api.github.com/repos/rileyman211/AI-Agent-Farm/contents/ULTRON_GET_LATEST_WINDOWS.ps1?ref=main" ^
    -o "%UPDATER%"
)

if not exist "%UPDATER%" (
  echo.
  echo [FAILED] Could not download the current updater after retries and fallback.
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
