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
py -3 price_pipeline_operator.py start
goto done
:use_python
python price_pipeline_operator.py start
:done
pause
