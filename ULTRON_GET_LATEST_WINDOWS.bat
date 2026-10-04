@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title ULTRON Get Latest

echo ============================================================
echo ULTRON - GET LATEST FROM GITHUB
echo ============================================================
echo This preserves local state, validates Commander/LIVE MONEY,
echo rolls application files back if validation fails, and restarts ULTRON.
echo.

set "UPDATER=%TEMP%\ULTRON_GET_LATEST_WINDOWS.ps1"
del /q "%UPDATER%" >nul 2>nul

echo [BOOTSTRAP] Resolving current GitHub main commit and fetching its updater...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$h=@{'Cache-Control'='no-cache';'Pragma'='no-cache'}; $b=Invoke-RestMethod -Headers $h 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'; $sha=$b.commit.sha; if(-not $sha){throw 'No GitHub head SHA returned'}; $u=('https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/'+$sha+'/ULTRON_GET_LATEST_WINDOWS.ps1?sha='+$sha); Invoke-WebRequest -UseBasicParsing -Headers $h $u -OutFile '%UPDATER%'; Write-Host ('      GitHub main: '+$sha)"
if errorlevel 1 (
  echo.
  echo [FAILED] Could not resolve/download the current updater.
  pause
  exit /b 1
)

findstr /C:"InstallRoot" "%UPDATER%" >nul
if errorlevel 1 (
  echo.
  echo [FAILED] Downloaded updater did not pass the bootstrap sanity check.
  del /q "%UPDATER%" >nul 2>nul
  pause
  exit /b 2
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%UPDATER%" -InstallRoot "%~dp0"
set "EXITCODE=%ERRORLEVEL%"

del /q "%UPDATER%" >nul 2>nul

if not "%EXITCODE%"=="0" (
  echo.
  echo [FAILED] ULTRON update did not complete.
  echo Your previous application files were preserved/restored when possible.
  pause
  exit /b %EXITCODE%
)

echo.
echo [SUCCESS] Latest ULTRON validated and restart requested.
timeout /t 2 /nobreak >nul
exit /b 0
