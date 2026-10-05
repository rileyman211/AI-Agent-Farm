@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "PY="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo {"ok":false,"error":"Python 3.10+ not found"}
  exit /b 1
)
%PY% "%~dp0ULTRON_CHAT_CONTROL_WINDOWS.py" %*
exit /b %ERRORLEVEL%
