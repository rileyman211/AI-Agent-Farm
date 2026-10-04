@echo off
setlocal EnableExtensions
cd /d "%~dp0"
rem v0.50 compatibility alias: all Windows setup is now one-click.
call ULTRON_ONE_CLICK_WINDOWS.bat
exit /b %ERRORLEVEL%