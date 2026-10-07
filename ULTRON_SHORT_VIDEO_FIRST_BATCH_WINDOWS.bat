@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title ULTRON Short Video - First Batch

echo ============================================================
echo ULTRON OWNED SHORT-VIDEO FARM - FIRST 7-VIDEO BATCH
echo ============================================================
echo.
echo This safely starts/reuses the local ULTRON runtime and queues
echo one short-video batch. If a batch is already open, it is reused.
echo No social upload, publishing, spending, or account action occurs.
echo.

call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 (
  echo [BLOCKED] Python 3.10+ is unavailable.
  exit /b 2
)

%PYTHON_CMD% tools\short_video_batch_launcher.py
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [BLOCKED] First short-video batch was not queued.
  exit /b %RC%
)

echo.
echo [OK] Short-video farm is working on the first batch.
echo Review will still stop at the normal Commander approval gate.
exit /b 0
