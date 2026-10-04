@echo off
setlocal EnableExtensions

rem Python 3.13 safety: old ULTRON builds shipped operator.py, which can shadow
rem Python's standard-library operator module and crash imports before ULTRON starts.
rem Quarantine stale copies before invoking any Python command.
if exist "%~dp0operator.py" (
  echo [MIGRATION] Quarantining legacy operator.py to prevent Python stdlib shadowing...
  ren "%~dp0operator.py" "operator_legacy_shadowed.py.disabled" >nul 2>nul
  if exist "%~dp0operator.py" del /q "%~dp0operator.py" >nul 2>nul
)
if exist "%~dp0src\operator.py" (
  echo [MIGRATION] Quarantining legacy src\operator.py to prevent Python stdlib shadowing...
  ren "%~dp0src\operator.py" "operator_legacy_shadowed.py.disabled" >nul 2>nul
  if exist "%~dp0src\operator.py" del /q "%~dp0src\operator.py" >nul 2>nul
)

rem Resolve a real Python runtime, not just the Windows Python install manager shim.
set "_ULTRON_PYTHON_CMD="
set "_ULTRON_PYTHON_EXE="

py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 set "_ULTRON_PYTHON_CMD=py -3"

if not defined _ULTRON_PYTHON_CMD (
  python -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "_ULTRON_PYTHON_CMD=python"
)

if not defined _ULTRON_PYTHON_CMD (
  py -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
  if not errorlevel 1 set "_ULTRON_PYTHON_CMD=py"
)

if not defined _ULTRON_PYTHON_CMD (
  where py >nul 2>nul
  if not errorlevel 1 (
    echo [BOOTSTRAP] Windows Python install manager was found, but no Python runtime is installed.
    echo [BOOTSTRAP] Installing the default Python runtime now with: py install default
    py install default
    if errorlevel 1 (
      echo [BLOCKED] Python runtime installation failed.
      echo Open a normal Command Prompt and run: py install default
      endlocal & exit /b 1
    )
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
    if not errorlevel 1 set "_ULTRON_PYTHON_CMD=py -3"
    if not defined _ULTRON_PYTHON_CMD (
      py -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
      if not errorlevel 1 set "_ULTRON_PYTHON_CMD=py"
    )
  )
)

if not defined _ULTRON_PYTHON_CMD (
  echo [BLOCKED] Python 3.10+ runtime was not found.
  echo If the Windows Python install manager is available, run: py install default
  echo Otherwise install Python 3 from python.org, then launch ULTRON again.
  endlocal & exit /b 1
)

for /f "usebackq delims=" %%I in (`%_ULTRON_PYTHON_CMD% -c "import sys; print(sys.executable)" 2^>nul`) do set "_ULTRON_PYTHON_EXE=%%I"
if not defined _ULTRON_PYTHON_EXE set "_ULTRON_PYTHON_EXE=%_ULTRON_PYTHON_CMD%"

echo [OK] Python runtime: %_ULTRON_PYTHON_EXE%
endlocal & set "PYTHON_CMD=%_ULTRON_PYTHON_CMD%" & set "PYTHON_EXE=%_ULTRON_PYTHON_EXE%" & exit /b 0