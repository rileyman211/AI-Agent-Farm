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

set "PYTHON_CMD="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 set "PYTHON_CMD=py -3"
if not defined PYTHON_CMD (
  python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PYTHON_CMD=python"
)

if not defined PYTHON_CMD (
  echo [FAILED] Python 3.10+ is required for the resilient ULTRON updater.
  echo Run ULTRON_PYTHON_WINDOWS.bat and retry.
  pause
  exit /b 1
)

set "PYUPDATER=%INSTALL_ROOT%\ULTRON_GET_LATEST_PYTHON.py"

if not exist "%PYUPDATER%" (
  echo [BOOTSTRAP] Recovering Python updater from private GitHub repo...
  set "PYUPDATER_TMP=%PYUPDATER%.tmp"
  del /q "%PYUPDATER_TMP%" >nul 2>nul

  where git >nul 2>nul
  if not errorlevel 1 if exist "%INSTALL_ROOT%\.git" (
    git -C "%INSTALL_ROOT%" fetch --quiet origin main >nul 2>nul
    if not errorlevel 1 (
      git -C "%INSTALL_ROOT%" show FETCH_HEAD:ULTRON_GET_LATEST_PYTHON.py > "%PYUPDATER_TMP%" 2>nul
      if not errorlevel 1 if exist "%PYUPDATER_TMP%" move /y "%PYUPDATER_TMP%" "%PYUPDATER%" >nul
    )
  )

  if not exist "%PYUPDATER%" (
    where gh >nul 2>nul
    if not errorlevel 1 (
      gh api -H "Accept: application/vnd.github.raw+json" "repos/rileyman211/AI-Agent-Farm/contents/ULTRON_GET_LATEST_PYTHON.py?ref=main" > "%PYUPDATER_TMP%" 2>nul
      if not errorlevel 1 if exist "%PYUPDATER_TMP%" move /y "%PYUPDATER_TMP%" "%PYUPDATER%" >nul
    )
  )

  if not exist "%PYUPDATER%" (
    echo [FAILED] Could not recover updater from the private GitHub repo.
    echo Sign in once with Git Credential Manager or GitHub CLI ^(gh auth login^), then rerun.
    del /q "%PYUPDATER_TMP%" >nul 2>nul
    pause
    exit /b 2
  )
)

findstr /C:"PYTHON GET LATEST" "%PYUPDATER%" >nul
if errorlevel 1 (
  echo [FAILED] Python updater failed sanity check.
  pause
  exit /b 3
)

set "ULTRON_INSTALL_ROOT=%INSTALL_ROOT%"
%PYTHON_CMD% "%PYUPDATER%" --root "%INSTALL_ROOT%"
set "EXITCODE=%ERRORLEVEL%"

if not "%EXITCODE%"=="0" (
  echo.
  echo [FAILED] ULTRON Python update did not complete.
  echo Previous application files were preserved/restored when possible.
  pause
  exit /b %EXITCODE%
)

echo.
echo [SUCCESS] Latest ULTRON validated and restart requested.
timeout /t 2 /nobreak >nul
exit /b 0
