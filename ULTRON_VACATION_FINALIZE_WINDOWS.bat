@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title ULTRON Vacation Finalize

echo ============================================================
echo ULTRON - ONE-CLICK VACATION FINALIZE
echo ============================================================
echo This will update ULTRON, force the live Ollama/web runtime,
echo run Vacation Mode preflight, arm seven-day schedules,
echo and write a final local status snapshot.
echo.

echo [1/4] Updating to latest tested GitHub main...
call "%~dp0ULTRON_GET_LATEST_WINDOWS.bat"
if errorlevel 1 (
  echo.
  echo [FAILED] Update failed. Vacation Mode was NOT armed.
  pause
  exit /b 1
)

echo.
echo [2/4] Arming strict Vacation Mode...
call "%~dp0ULTRON_VACATION_MODE_WINDOWS.bat"
if errorlevel 1 (
  echo.
  echo [FAILED] Vacation Mode preflight/arming failed.
  echo Check data\vacation_runtime.log and data\vacation_mode.log.
  pause
  exit /b 2
)

echo.
echo [3/4] Capturing project status...
if exist "%~dp0ULTRON_PROJECT_STATUS_WINDOWS.bat" (
  call "%~dp0ULTRON_PROJECT_STATUS_WINDOWS.bat"
)

echo.
echo [4/4] Final verification...
if exist "%~dp0ULTRON_CHAT_CONTROL_WINDOWS.bat" (
  call "%~dp0ULTRON_CHAT_CONTROL_WINDOWS.bat" "vacation status"
  if errorlevel 1 (
    echo [WARNING] Vacation status command returned nonzero. Review the status files before leaving.
    pause
    exit /b 3
  )
)

echo.
echo ============================================================
echo [READY] ULTRON Vacation Mode finalize completed.
echo Leave this PC plugged in and connected to the internet.
echo Status: %~dp0active_cash\VACATION_STATUS.html
echo Runtime log: %~dp0data\vacation_runtime.log
echo Vacation log: %~dp0data\vacation_mode.log
echo ============================================================
timeout /t 4 /nobreak >nul
exit /b 0
