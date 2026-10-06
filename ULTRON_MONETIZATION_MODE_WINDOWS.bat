@echo off
setlocal
cd /d "%~dp0"
set "PY=C:\Users\Riley\AppData\Local\Programs\Python\Python313\python.exe"
if exist "%PY%" (
  "%PY%" "%~dp0ULTRON_MONETIZATION_MODE_WINDOWS.py"
) else (
  py -3 "%~dp0ULTRON_MONETIZATION_MODE_WINDOWS.py"
)
exit /b %ERRORLEVEL%