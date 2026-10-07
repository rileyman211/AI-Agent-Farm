@echo off
setlocal
cd /d "%~dp0"
set "MANIFEST=%~1"
if "%MANIFEST%"=="" set "MANIFEST=config\short_video_render_example.json"
set "MODE=%~2"
if "%MODE%"=="" set "MODE=materialize"
echo ============================================================
echo ULTRON SHORT VIDEO LOCAL RENDERER
echo Manifest: %MANIFEST%
echo Mode:     %MODE%
echo ============================================================
py -3 tools\short_video_render.py "%MANIFEST%" --mode "%MODE%" --output-dir "data\short_video_renders"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo Renderer stopped with exit code %RC%.
  echo If materialize works but render fails, install ffmpeg and ensure ffmpeg.exe is on PATH.
  exit /b %RC%
)
echo.
echo Done. Nothing was uploaded or published.
endlocal
