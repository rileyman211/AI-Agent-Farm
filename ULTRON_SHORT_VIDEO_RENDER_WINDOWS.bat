@echo off
setlocal
cd /d "%~dp0"
set "MANIFEST=%~1"
if "%MANIFEST%"=="" set "MANIFEST=config\short_video_render_example.json"
set "MODE=%~2"
if "%MODE%"=="" set "MODE=materialize"
set "NARRATION=%~3"
if "%NARRATION%"=="" set "NARRATION=none"

echo ============================================================
echo ULTRON SHORT VIDEO LOCAL RENDERER
echo Manifest:  %MANIFEST%
echo Mode:      %MODE%
echo Narration: %NARRATION%
echo ============================================================

where ffmpeg >nul 2>nul
if /I "%MODE%"=="render" if errorlevel 1 (
  echo.
  echo FFmpeg is required for MP4 rendering and was not found on PATH.
  echo Run: winget install --id Gyan.FFmpeg -e
  echo Then close and reopen this terminal.
  exit /b 3
)

py -3 tools\short_video_render.py "%MANIFEST%" --mode "%MODE%" --narration "%NARRATION%" --output-dir "data\short_video_renders"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo Renderer stopped with exit code %RC%.
  exit /b %RC%
)

echo.
echo Done. Output is under data\short_video_renders.
echo Nothing was uploaded or published.
endlocal
