@echo off
setlocal
cd /d "%~dp0"
title ULTRON Get Latest

echo ============================================================
echo ULTRON - GET LATEST FROM GITHUB
echo ============================================================
echo This preserves local state, validates the new Commander layer,
echo rolls application files back if validation fails, and restarts ULTRON.
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ULTRON_GET_LATEST_WINDOWS.ps1"
set "EXITCODE=%ERRORLEVEL%"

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
