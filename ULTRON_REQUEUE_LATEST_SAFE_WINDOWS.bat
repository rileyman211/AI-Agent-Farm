@echo off
setlocal EnableExtensions DisableDelayedExpansion
title ULTRON v0.50 - Requeue Latest Safe Commander Failures

echo ============================================================
echo ULTRON v0.50 - SAFE LATEST COMMANDER REQUEUE
echo ============================================================
echo This requeues only allowlisted local-only failures from the
echo newest Commander batch. It refuses missions that reached
echo approval, SHIPPING, or any external-action plan/receipt.
echo.

call "%~dp0ULTRON_PYTHON_WINDOWS.bat"
if errorlevel 1 (
  echo [BLOCKED] A working Python runtime is required.
  pause
  exit /b 1
)

rem Find the STATEFUL install by durable state files, not by the folder this
rem launcher happens to live in. Prefer Riley's known long-lived install.
set "TARGET_ROOT="
call :TryRoot "F:\Documents\Ultron\Ultron v v0.4\src"
if not defined TARGET_ROOT call :TryRoot "F:\Documents\Ultron\ULTRON_CURRENT\src"
if not defined TARGET_ROOT call :TryRoot "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
if not defined TARGET_ROOT call :TryRoot "%USERPROFILE%\Documents\Ultron\Ultron v v0.4\src"

if not defined TARGET_ROOT (
  echo [BLOCKED] Could not find a stateful ULTRON install.
  echo Required under one root: data\commander_batch.json, data\automation.sqlite3, data\state.json
  echo No files were changed.
  pause
  exit /b 3
)

if "%TARGET_ROOT:~-1%"=="\" set "TARGET_ROOT=%TARGET_ROOT:~0,-1%"
set "ULTRON_REQUEUE_ROOT=%TARGET_ROOT%"

echo [TARGET] %TARGET_ROOT%
echo.

"%PYTHON_EXE%" "%~dp0tools\requeue_latest_commander_safe_failures.py"
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
  echo [OK] Safe failed jobs were requeued. Start ULTRON normally.
) else (
  echo [NO CHANGE] No allowlisted safe failure was requeued. Review the output above.
)
pause
exit /b %RC%

:TryRoot
set "CANDIDATE=%~1"
echo %CANDIDATE% | findstr /I /C:"\_update_backups\" /C:"\_safe_batch_requeue_backup_" >nul
if not errorlevel 1 goto :eof
if "%CANDIDATE:~-1%"=="\" set "CANDIDATE=%CANDIDATE:~0,-1%"
if not exist "%CANDIDATE%\data\commander_batch.json" goto :eof
if not exist "%CANDIDATE%\data\automation.sqlite3" goto :eof
if not exist "%CANDIDATE%\data\state.json" goto :eof
set "TARGET_ROOT=%CANDIDATE%"
goto :eof
