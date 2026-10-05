@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title ULTRON v0.50.1 One-Click Windows Setup / Start

echo ============================================================
echo ULTRON v0.50.1 - ONE-CLICK WINDOWS SETUP / START
echo ============================================================
echo.
echo This launcher is self-contained in the repository ZIP.
echo It validates the extracted ULTRON folder, creates local state
echo storage when needed, and hands off to the supported starter.
echo.

if not exist "%~dp0runtime.py" (
  echo [FAILED] runtime.py is missing from this folder.
  echo Re-extract the complete ULTRON ZIP and run this file from its root.
  pause
  exit /b 2
)

if not exist "%~dp0ULTRON_LIVE_WINDOWS.bat" (
  echo [FAILED] ULTRON_LIVE_WINDOWS.bat is missing from this folder.
  echo Re-extract the complete ULTRON ZIP.
  pause
  exit /b 3
)

if not exist "%~dp0data" (
  echo [SETUP] Creating local ULTRON state folder...
  mkdir "%~dp0data"
  if errorlevel 1 (
    echo [FAILED] Could not create the local data folder.
    pause
    exit /b 4
  )
)

echo [OK] ULTRON source tree is complete.
echo [START] Handing off to the LIVE StarNet revenue-farm launcher...
echo [SAFETY] External send/publish/account/spend/payment actions remain gated.
echo.
call "%~dp0ULTRON_LIVE_WINDOWS.bat"
set "EXITCODE=%ERRORLEVEL%"

if not "%EXITCODE%"=="0" (
  echo.
  echo [FAILED] ULTRON starter exited with code %EXITCODE%.
  pause
  exit /b %EXITCODE%
)

exit /b 0
