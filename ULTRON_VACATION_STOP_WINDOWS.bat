@echo off
setlocal EnableExtensions
cd /d "%~dp0"
py -3 "%~dp0ULTRON_VACATION_MODE_WINDOWS.py" --stop
if errorlevel 1 python "%~dp0ULTRON_VACATION_MODE_WINDOWS.py" --stop
pause
