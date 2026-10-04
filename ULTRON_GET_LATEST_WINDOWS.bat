@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title ULTRON Get Latest

echo ============================================================
echo ULTRON - GET LATEST FROM GITHUB
echo ============================================================
echo This preserves local state, validates Commander/LIVE MONEY,
echo rolls application files back if validation fails, and restarts ULTRON.
echo.

set "UPDATER=%TEMP%\ULTRON_GET_LATEST_WINDOWS.ps1"

echo [BOOTSTRAP] Fetching the latest updater from your GitHub repo...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Invoke-WebRequest -UseBasicParsing 'https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/main/ULTRON_GET_LATEST_WINDOWS.ps1' -OutFile '%UPDATER%'"
if errorlevel 1 (
  echo.
  echo [FAILED] Could not download the updater.
  echo Check internet access and retry.
  pause
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%UPDATER%" -InstallRoot "%~dp0"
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
timeout /t 2 /nobreak >nul
exit /b 0
