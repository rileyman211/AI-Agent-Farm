@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title ULTRON Overnight Revenue Farm

echo ============================================================
echo ULTRON - OVERNIGHT REVENUE FARM
echo ============================================================
echo.
echo Arms the same bounded seven-day Vacation Mode:
echo - Active Cash Buyer Scout
echo - Money Opportunity Scout
echo - Passive Income Factory
echo - local-only QA auto-continue
echo - keep-awake/runtime recovery
echo - remote phone bridge watchdog when available
echo.
echo External send/publish/account/spend/payment actions remain gated.
echo.

call "%~dp0ULTRON_VACATION_MODE_WINDOWS.bat"
exit /b %ERRORLEVEL%
