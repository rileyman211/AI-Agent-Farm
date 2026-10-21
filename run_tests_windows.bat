@echo off
setlocal
cd /d "%~dp0"
call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 (
  echo [BLOCKED] Python runtime setup failed.
  pause
  exit /b 1
)
%PYTHON_CMD% digital_product_launch\build_buyer_download.py
if errorlevel 1 (
  echo [BLOCKED] Buyer-package test preparation failed.
  pause
  exit /b 1
)
%PYTHON_CMD% digital_product_launch\validate_upload.py digital_product_launch\BUYER_DOWNLOAD.zip
if errorlevel 1 (
  echo [BLOCKED] Buyer-package structural validation failed.
  pause
  exit /b 1
)
%PYTHON_CMD% -m unittest discover -s tests -v
set "EXITCODE=%ERRORLEVEL%"
pause
exit /b %EXITCODE%
