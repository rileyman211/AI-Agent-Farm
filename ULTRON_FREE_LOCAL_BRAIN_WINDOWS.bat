@echo off
setlocal EnableExtensions
title ULTRON Free Local Brain Setup

echo ============================================================
echo ULTRON - FREE LOCAL BRAIN SETUP (OLLAMA)
echo ============================================================
echo This uses Ollama locally. No API key, no StarNet credits,
echo and no paid model account are required.
echo.

set "MODELROOT=F:\Documents\Ultron\ollama-models"
if not exist "F:\Documents\Ultron" (
  set "MODELROOT=%USERPROFILE%\Documents\Ultron\ollama-models"
)
echo [MODEL STORAGE] %MODELROOT%
mkdir "%MODELROOT%" >nul 2>nul

echo [1/5] Saving Ollama model location for this Windows account...
setx OLLAMA_MODELS "%MODELROOT%" >nul

where ollama >nul 2>nul
if errorlevel 1 (
  echo [2/5] Installing Ollama...
  where winget >nul 2>nul
  if errorlevel 1 (
    echo [BLOCKED] winget was not found. Install Ollama from ollama.com, then run this file again.
    pause
    exit /b 2
  )
  winget install --id Ollama.Ollama -e --source winget --accept-package-agreements --accept-source-agreements
  if errorlevel 1 (
    echo [BLOCKED] Ollama installation failed.
    pause
    exit /b 3
  )
) else (
  echo [2/5] Ollama already installed.
)

echo [3/5] Starting/restarting Ollama with F-drive model storage...
taskkill /IM ollama.exe /F >nul 2>nul
set "OLLAMA_MODELS=%MODELROOT%"
start "OLLAMA LOCAL BRAIN" /min cmd /c "set OLLAMA_MODELS=%MODELROOT%&& ollama serve"
timeout /t 4 /nobreak >nul

echo [4/5] Pulling qwen3:8b. First download can take a while...
ollama pull qwen3:8b
if errorlevel 1 (
  echo [BLOCKED] Model download failed.
  echo Check internet connection and free space, then run this file again.
  pause
  exit /b 4
)

echo [5/5] Verifying local model...
ollama list
if errorlevel 1 (
  echo [BLOCKED] Ollama did not respond correctly.
  pause
  exit /b 5
)

echo.
echo ============================================================
echo [SUCCESS] FREE LOCAL BRAIN IS READY
echo ============================================================
echo In StarNet:
echo   1. Click OLLAMA - Free local
echo   2. Select qwen3:8b
echo   3. Click WAKE OVERSEER
echo.
echo Then return to ULTRON Commander and run LIVE MONEY.
echo.
pause
