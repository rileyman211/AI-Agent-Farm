@echo off
setlocal
cd /d "%~dp0"
echo Installing ULTRON v0.50 local dependencies...
call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 (
  echo [BLOCKED] Python runtime setup failed.
  pause
  exit /b 1
)

%PYTHON_CMD% -m pip --version >nul 2>nul
if errorlevel 1 (
  echo [BOOTSTRAP] pip is missing. Enabling it with ensurepip...
  %PYTHON_CMD% -m ensurepip --upgrade
  if errorlevel 1 (
    echo [BLOCKED] pip could not be enabled.
    pause
    exit /b 2
  )
)

%PYTHON_CMD% -m pip install -r requirements.txt
if errorlevel 1 (
  echo [BLOCKED] Dependency installation failed.
  pause
  exit /b 3
)

echo.
echo Dependencies installed. You can now run ULTRON_START_WINDOWS.bat.
pause