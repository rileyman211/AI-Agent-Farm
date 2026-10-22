@echo off
setlocal
cd /d "%~dp0"
py -3 -c "import sys;raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 goto use_py
python -c "import sys;raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 goto use_python
echo Python 3.10 or newer is required. Use your existing ULTRON Python runtime.
goto done
:use_py
py -3 install_price_outreach.py
if errorlevel 1 goto failed
goto success
:use_python
python install_price_outreach.py
if errorlevel 1 goto failed
:success
echo Restart ULTRON, then open Price Marketing outreach.
goto done
:failed
echo Installation did not complete. Read the error above. No email was sent.
:done
pause
