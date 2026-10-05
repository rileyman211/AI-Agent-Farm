@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo ============================================================
echo ULTRON - PROJECT SYNC STATUS
echo ============================================================
set "PY="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo [FAILED] Python 3.10+ is required.
  pause
  exit /b 1
)
%PY% "%~dp0ULTRON_PROJECT_STATUS_WINDOWS.py"
set "EC=%ERRORLEVEL%"
echo.
if not "%EC%"=="0" (
  echo [FAILED] Could not read the live ULTRON runtime.
  echo Start ULTRON first, then run this file again.
  pause
  exit /b %EC%
)
echo [OK] Canonical local status snapshot written to data\PROJECT_SYNC_STATUS.json
pause
exit /b 0
