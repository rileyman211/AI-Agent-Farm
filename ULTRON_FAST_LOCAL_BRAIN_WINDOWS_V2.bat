@echo off
setlocal EnableExtensions
title ULTRON Fast Local Brain v2

echo ============================================================
echo ULTRON - FAST FREE LOCAL BRAIN V2
echo ============================================================
echo Finds Ollama directly, stores models on F:, pulls qwen3:1.7b,
echo warms it, verifies it, then opens StarNet.
echo.

set "MODELROOT=F:\Documents\Ultron\ollama-models"
if not exist "F:\Documents\Ultron" set "MODELROOT=%USERPROFILE%\Documents\Ultron\ollama-models"
mkdir "%MODELROOT%" >nul 2>nul
setx OLLAMA_MODELS "%MODELROOT%" >nul
set "OLLAMA_MODELS=%MODELROOT%"
set "OLLAMA_KEEP_ALIVE=24h"

set "OLLAMA_EXE="
for /f "delims=" %%I in ('where ollama.exe 2^>nul') do if not defined OLLAMA_EXE set "OLLAMA_EXE=%%I"
if not defined OLLAMA_EXE if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not defined OLLAMA_EXE if exist "%ProgramFiles%\Ollama\ollama.exe" set "OLLAMA_EXE=%ProgramFiles%\Ollama\ollama.exe"
if not defined OLLAMA_EXE (
  echo [1/6] Ollama not found. Installing...
  where winget >nul 2>nul
  if errorlevel 1 (
    echo [BLOCKED] winget not found. Install Ollama manually, then run this again.
    pause
    exit /b 2
  )
  winget install --id Ollama.Ollama -e --source winget --accept-package-agreements --accept-source-agreements
  if errorlevel 1 (
    echo [BLOCKED] Ollama installation failed.
    pause
    exit /b 3
  )
  if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
  if not defined OLLAMA_EXE if exist "%ProgramFiles%\Ollama\ollama.exe" set "OLLAMA_EXE=%ProgramFiles%\Ollama\ollama.exe"
) else (
  echo [1/6] Ollama found:
  echo       %OLLAMA_EXE%
)

if not defined OLLAMA_EXE (
  echo [BLOCKED] Ollama is installed but ollama.exe could not be located.
  pause
  exit /b 4
)

echo [MODEL STORAGE] %MODELROOT%

echo [2/6] Restarting Ollama server...
taskkill /IM ollama.exe /F >nul 2>nul
start "OLLAMA LOCAL BRAIN" /min cmd /c "set OLLAMA_MODELS=%MODELROOT%&& set OLLAMA_KEEP_ALIVE=24h&& ^"%OLLAMA_EXE%^" serve"

echo [3/6] Waiting for Ollama local API...
set "READY="
for /l %%N in (1,1,20) do (
  powershell.exe -NoLogo -NoProfile -Command "try { $r=Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2; if($null -ne $r){exit 0} } catch {}; exit 1" >nul 2>nul
  if not errorlevel 1 (
    set "READY=1"
    goto :api_ready
  )
  timeout /t 1 /nobreak >nul
)
:api_ready
if not defined READY (
  echo [BLOCKED] Ollama local API did not become ready on 127.0.0.1:11434.
  pause
  exit /b 5
)

echo [4/6] Downloading qwen3:1.7b...
"%OLLAMA_EXE%" pull qwen3:1.7b
if errorlevel 1 goto :failed

echo [5/6] Warming qwen3:1.7b...
"%OLLAMA_EXE%" run qwen3:1.7b "Reply with exactly READY and nothing else."
if errorlevel 1 goto :failed

echo [6/6] Verifying model is installed...
"%OLLAMA_EXE%" list
if errorlevel 1 goto :failed

echo.
echo ============================================================
echo [SUCCESS] FAST LOCAL BRAIN IS READY
echo ============================================================
echo Model: qwen3:1.7b
echo Ollama API: http://127.0.0.1:11434
echo StarNet: http://127.0.0.1:8787
echo.
start "" "http://127.0.0.1:8787"
echo In StarNet choose OLLAMA then qwen3:1.7b and WAKE OVERSEER.
echo.
pause
exit /b 0

:failed
echo.
echo [BLOCKED] Model setup failed. The exact error is above.
pause
exit /b 1
