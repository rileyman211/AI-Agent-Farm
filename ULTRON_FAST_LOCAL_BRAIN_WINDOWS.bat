@echo off
setlocal EnableExtensions
title ULTRON Fast Free Local Brain

echo ============================================================
echo ULTRON - FAST FREE LOCAL BRAIN
echo ============================================================
echo Switching from qwen3:8b to qwen3:1.7b for faster responses.
echo No API key. No StarNet credits. No paid model account.
echo.

set "MODELROOT=F:\Documents\Ultron\ollama-models"
if not exist "F:\Documents\Ultron" set "MODELROOT=%USERPROFILE%\Documents\Ultron\ollama-models"
mkdir "%MODELROOT%" >nul 2>nul
setx OLLAMA_MODELS "%MODELROOT%" >nul
set "OLLAMA_MODELS=%MODELROOT%"
set "OLLAMA_KEEP_ALIVE=24h"

where ollama >nul 2>nul
if errorlevel 1 (
  echo [BLOCKED] Ollama is not installed. Run ULTRON_FREE_LOCAL_BRAIN_WINDOWS.bat first.
  pause
  exit /b 2
)

echo [1/4] Restarting Ollama with F-drive model storage...
taskkill /IM ollama.exe /F >nul 2>nul
start "OLLAMA FAST LOCAL BRAIN" /min cmd /c "set OLLAMA_MODELS=%MODELROOT%&& set OLLAMA_KEEP_ALIVE=24h&& ollama serve"
timeout /t 4 /nobreak >nul

echo [2/4] Downloading qwen3:1.7b...
ollama pull qwen3:1.7b
if errorlevel 1 goto :failed

echo [3/4] Warming the model before StarNet uses it...
echo This warm-up may take a little longer once, then the model stays loaded.
ollama run qwen3:1.7b "Reply with exactly READY and nothing else."
if errorlevel 1 goto :failed

echo [4/4] Verifying local model list...
ollama list
if errorlevel 1 goto :failed

echo.
echo ============================================================
echo [SUCCESS] FAST LOCAL BRAIN READY
echo ============================================================
echo In StarNet:
echo   CONNECT A BRAIN ^> OLLAMA
echo   Choose: qwen3:1.7b
echo   Then click WAKE OVERSEER.
echo.
echo Keep the Ollama window/process running while ULTRON is working.
echo.
pause
exit /b 0

:failed
echo.
echo [BLOCKED] Fast local model setup failed. Read the error above.
pause
exit /b 1
