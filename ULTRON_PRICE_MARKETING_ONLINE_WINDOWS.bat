@echo off
setlocal
cd /d "%~dp0"
title ULTRON - Price Marketing Online Mode
echo ============================================================
echo ULTRON - PRICE MARKETING ONLINE PROSPECTING
echo ============================================================
echo.
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 "%~dp0ULTRON_PRICE_MARKETING_ONLINE_WINDOWS.py"
) else (
  python "%~dp0ULTRON_PRICE_MARKETING_ONLINE_WINDOWS.py"
)
echo.
if errorlevel 1 (
  echo [FAILED] Price Marketing Online Mode did not arm.
  pause
  exit /b 1
)
echo [OK] Daily online prospecting is armed.
pause
