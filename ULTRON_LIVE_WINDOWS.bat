@echo off
setlocal
cd /d "%~dp0"
title ULTRON v0.50 Live StarNet Launch

echo ============================================================
echo ULTRON v0.50 - LIVE STARNET / REVENUE FARM START
echo ============================================================
echo.

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0launch_price_marketing_farm_windows.ps1"
set "EXITCODE=%ERRORLEVEL%"

if not "%EXITCODE%"=="0" (
  echo.
  echo [BLOCKED] Live launcher exited with code %EXITCODE%.
  echo The error should be visible above.
  echo.
  pause
)

exit /b %EXITCODE%
