@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title ULTRON v0.50 One-Click Windows Setup

echo ============================================================
echo ULTRON v0.50 - ONE-CLICK WINDOWS SETUP / UPGRADE / START
echo ============================================================
echo.
echo No folder paths or confirmation phrases are required.
echo ULTRON will auto-detect the existing install, preserve state,
echo validate the upgrade, roll back automatically on failure,
echo and start the verified installation when complete.
echo.

call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 (
  echo.
  echo [FAILED] ULTRON could not obtain a working Python 3.10+ runtime.
  echo Nothing was changed.
  pause
  exit /b 1
)

%PYTHON_CMD% upgrade_ultron_windows.py --auto --full-tests
set "EXITCODE=%ERRORLEVEL%"
if not "%EXITCODE%"=="0" (
  echo.
  echo [FAILED] One-click setup did not complete.
  echo If an upgrade had started, ULTRON attempted automatic rollback.
  pause
  exit /b %EXITCODE%
)

echo.
echo [SUCCESS] ULTRON v0.50 is installed, validated, and starting now.
timeout /t 3 /nobreak >nul
exit /b 0