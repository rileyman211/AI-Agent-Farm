@echo off
setlocal
cd /d "%~dp0"
title ULTRON v0.50 Operator Launch

echo ============================================================
echo ULTRON v0.50 - SAFE ONE-COMMAND LOCAL START
echo ============================================================

echo [0/5] Resolving Python runtime...
call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 (
  echo.
  echo [BLOCKED] ULTRON could not obtain a working Python 3.10+ runtime.
  pause
  exit /b 1
)

echo [1/5] Running local launch doctor...
%PYTHON_CMD% ultron_operator.py doctor
if errorlevel 1 (
  echo.
  echo [RECOVERY] Doctor failed. Attempting one automatic local dependency bootstrap...
  %PYTHON_CMD% -m pip --version >nul 2>nul
  if errorlevel 1 %PYTHON_CMD% -m ensurepip --upgrade
  %PYTHON_CMD% -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [BLOCKED] Dependency bootstrap failed.
    pause
    exit /b 2
  )
  echo [RECOVERY] Re-running doctor after dependency install...
  %PYTHON_CMD% ultron_operator.py doctor
  if errorlevel 1 (
    echo [BLOCKED] Doctor still fails after dependency bootstrap.
    echo Open ULTRON_OPERATOR_WINDOWS.bat and choose 8 for the detailed local doctor.
    pause
    exit /b 2
  )
)

echo [2/5] Preserving current local state if any exists...
%PYTHON_CMD% ultron_operator.py backup --skip-empty
if errorlevel 1 (
  echo.
  echo [BLOCKED] Backup failed. ULTRON will not start until local state can be preserved.
  pause
  exit /b 3
)

echo [3/5] Opening local control surface...
start "" http://127.0.0.1:8765/?view=commander

echo [4/5] Starting ULTRON v0.50 in local simulation mode...
set "ULTRON_MODE=simulation"

echo [5/5] Runtime attached. Keep this window open while ULTRON is running.
%PYTHON_CMD% runtime.py
set "EXITCODE=%ERRORLEVEL%"

echo.
echo ULTRON runtime exited with code %EXITCODE%.
pause
exit /b %EXITCODE%