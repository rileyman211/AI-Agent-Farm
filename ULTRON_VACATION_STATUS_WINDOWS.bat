@echo off
setlocal EnableExtensions
set "STATUS=%~dp0active_cash\VACATION_STATUS.html"
if not exist "%STATUS%" (
  echo Vacation status page does not exist yet.
  echo Run ULTRON_VACATION_MODE_WINDOWS.bat first.
  pause
  exit /b 1
)
start "" "%STATUS%"
exit /b 0
