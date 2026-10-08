@echo off
setlocal EnableExtensions
cd /d "%~dp0"
call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 exit /b 2
if "%~1"=="" (
  echo Usage:
  echo   ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat status
  echo   ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat configure youtube_shorts
  echo   ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat configure tiktok
  echo   ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat configure instagram_reels
  echo   ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat configure facebook_reels
  echo.
  echo After platform public-post approval:
  echo   ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat audit youtube_shorts
  echo   ULTRON_SHORT_VIDEO_SOCIAL_SETUP_WINDOWS.bat audit tiktok
  exit /b 0
)
%PYTHON_CMD% tools\short_video_social_setup.py %*
exit /b %ERRORLEVEL%
