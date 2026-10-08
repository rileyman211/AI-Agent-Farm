@echo off
setlocal
cd /d "%~dp0"
title ULTRON v0.50 Direct Local Revenue Farm

echo ============================================================
echo ULTRON v0.50 - DIRECT LOCAL OLLAMA / REVENUE FARM START
echo ============================================================
echo.
echo Worker inference: local Ollama qwen3:8b
echo Research: bounded read-only public web tools
echo StarNet: bypassed for unattended worker inference
echo.

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0launch_local_ollama_farm_windows.ps1"
set "EXITCODE=%ERRORLEVEL%"

if not "%EXITCODE%"=="0" (
  echo.
  echo [BLOCKED] Direct-local launcher exited with code %EXITCODE%.
  echo Check the launcher log or run the diagnostic command to investigate.
  echo [REPAIR] Returning nonzero exit code to the caller without waiting for input.
)

exit /b %EXITCODE%