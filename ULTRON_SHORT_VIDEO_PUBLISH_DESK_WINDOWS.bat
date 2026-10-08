@echo off
setlocal EnableExtensions
cd /d "%~dp0"
call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 exit /b 2
if "%~1"=="" (
  %PYTHON_CMD% tools\short_video_publish_cli.py status
) else (
  %PYTHON_CMD% tools\short_video_publish_cli.py %*
)
exit /b %ERRORLEVEL%
