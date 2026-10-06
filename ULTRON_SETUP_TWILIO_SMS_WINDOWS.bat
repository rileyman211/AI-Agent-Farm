@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ULTRON_SETUP_TWILIO_SMS_WINDOWS.ps1"
pause