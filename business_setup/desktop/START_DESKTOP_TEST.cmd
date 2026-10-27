@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Price Marketing - Desktop Test

py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if not errorlevel 1 goto use_py
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if not errorlevel 1 goto use_python
echo Python 3.10 or newer was not found. Nothing was installed or started.
echo Use an existing Python installation to run connected_preview.py.
pause
exit /b 2

:use_py
py -3 "%~dp0connected_preview.py" %*
set "PM_DESKTOP_RESULT=%ERRORLEVEL%"
goto finish

:use_python
python "%~dp0connected_preview.py" %*
set "PM_DESKTOP_RESULT=%ERRORLEVEL%"

:finish
if "%PM_DESKTOP_RESULT%"=="0" exit /b 0
echo.
echo The desktop test could not start. Review the message above.
echo No existing ULTRON process, account or scheduled task was changed.
pause
exit /b %PM_DESKTOP_RESULT%
