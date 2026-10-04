@echo off
setlocal
cd /d "%~dp0"
title ULTRON v0.50 - Requeue Latest Safe Commander Failures

echo ============================================================
echo ULTRON v0.50 - SAFE LATEST COMMANDER REQUEUE
echo ============================================================
echo This requeues only allowlisted local-only failures from the
echo newest Commander batch. It refuses missions that reached
echo approval, SHIPPING, or any external-action plan/receipt.
echo.

call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 (
  echo [BLOCKED] A working Python runtime is required.
  pause
  exit /b 1
)

%PYTHON_CMD% tools\requeue_latest_commander_safe_failures.py --root "%~dp0"
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
  echo [OK] Safe failed jobs were requeued. Start ULTRON normally.
) else (
  echo [NO CHANGE] No allowlisted safe failure was requeued. Review the output above.
)
pause
exit /b %RC%
