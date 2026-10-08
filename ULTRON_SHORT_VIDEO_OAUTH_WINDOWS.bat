@echo off
setlocal EnableExtensions
cd /d "%~dp0"
call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 exit /b 2

if "%~1"=="" (
  echo ============================================================
  echo ULTRON SHORT-VIDEO OAUTH
  echo ============================================================
  echo.
  echo Status:
  %PYTHON_CMD% tools\short_video_oauth_setup.py status
  echo.
  echo Authorize YouTube:
  echo   ULTRON_SHORT_VIDEO_OAUTH_WINDOWS.bat authorize youtube_shorts
  echo.
  echo Authorize TikTok:
  echo   ULTRON_SHORT_VIDEO_OAUTH_WINDOWS.bat authorize tiktok
  exit /b 0
)

%PYTHON_CMD% tools\short_video_oauth_setup.py %*
exit /b %ERRORLEVEL%
