@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo ============================================================
echo ULTRON - MAKE ULTRON_CURRENT CANONICAL / CLEAN OLD BUILDS
echo ============================================================
echo.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0ULTRON_CLEAN_OLD_BUILDS_WINDOWS.ps1"
set "EC=%ERRORLEVEL%"
echo.
if not "%EC%"=="0" (
  echo [FAILED] Cleanup stopped. Old builds may have been preserved.
  pause
  exit /b %EC%
)
echo [DONE] ULTRON_CURRENT is now the one canonical build.
pause
exit /b 0
