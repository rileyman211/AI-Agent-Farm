@echo off
setlocal
cd /d "%~dp0"
call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 (
  echo [BLOCKED] A working Python runtime is required.
  pause
  exit /b 1
)
set ULTRON_MODE=ollama
set /p OLLAMA_MODEL=Ollama model name [llama3.2]:
if "%OLLAMA_MODEL%"=="" set OLLAMA_MODEL=llama3.2
start "" http://127.0.0.1:8765
%PYTHON_CMD% runtime.py