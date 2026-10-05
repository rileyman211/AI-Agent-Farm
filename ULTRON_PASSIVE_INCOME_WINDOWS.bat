@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo ============================================================
echo ULTRON - PASSIVE INCOME FARM - ONE CLICK
echo ============================================================
echo.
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
%PY% "%~dp0ULTRON_PASSIVE_INCOME_WINDOWS.py"
set "EC=%ERRORLEVEL%"
echo.
if not "%EC%"=="0" (
  echo [FAILED] Passive Income launcher did not queue work.
  pause
  exit /b %EC%
)
echo [DONE] Passive Income Factory is queued.
timeout /t 2 /nobreak >nul
exit /b 0
