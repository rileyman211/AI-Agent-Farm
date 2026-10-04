@echo off
setlocal
cd /d "%~dp0"
title ULTRON v0.50 Local Recovery

echo ============================================================
echo ULTRON v0.50 - CHECKSUM-VERIFIED LOCAL STATE RECOVERY
echo ============================================================
echo Stop the ULTRON runtime before recovery.
echo.

call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 (
  echo [BLOCKED] A working Python runtime is required for recovery.
  pause
  exit /b 1
)

set /p "BACKUP_DIR=Paste the backup folder path: "
if "%BACKUP_DIR%"=="" exit /b 1

echo.
echo Verifying backup checksums first...
%PYTHON_CMD% ultron_operator.py verify-backup "%BACKUP_DIR%"
if errorlevel 1 (
  echo [BLOCKED] Backup verification failed. Nothing was restored.
  pause
  exit /b 2
)

echo.
echo Type RESTORE LOCAL STATE exactly to continue.
set /p "CONFIRM=> "
if not "%CONFIRM%"=="RESTORE LOCAL STATE" (
  echo Confirmation did not match. Nothing was restored.
  pause
  exit /b 3
)

%PYTHON_CMD% ultron_operator.py restore "%BACKUP_DIR%" --confirm "RESTORE LOCAL STATE"
if errorlevel 1 (
  echo [FAILED] Restore was not completed.
  pause
  exit /b 4
)

echo.
echo Recovery completed. A pre-restore safety backup was created when prior local state existed.
pause