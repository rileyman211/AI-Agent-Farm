@echo off
setlocal
cd /d "%~dp0"
call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 (
  echo [BLOCKED] Python runtime setup failed.
  pause
  exit /b 1
)
%PYTHON_CMD% -m unittest discover -s tests -v
set "EXITCODE=%ERRORLEVEL%"
pause
exit /b %EXITCODE%