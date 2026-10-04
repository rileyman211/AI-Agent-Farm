@echo off
setlocal EnableExtensions
title ULTRON Fix StarNet 401 + Run

echo ============================================================
echo ULTRON - FIX STARNET 401 + LIVE RUN
echo ============================================================
echo Repairs only the ULTRON-to-StarNet bridge launcher.
echo Your StarNet workspace and Ollama models are preserved.
echo.

set "ROOT="
if exist "F:\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT if exist "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT (
  echo [BLOCKED] Could not find ULTRON_CURRENT\src.
  pause
  exit /b 2
)

set "TMPPS=%TEMP%\launch_price_marketing_farm_windows.ps1"
set "BACKUP=%ROOT%\launch_price_marketing_farm_windows.ps1.pre-401-fix"
del /q "%TMPPS%" >nul 2>nul

echo [1/4] Resolving current GitHub main...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$h=@{'Cache-Control'='no-cache';'Pragma'='no-cache'}; $b=Invoke-RestMethod -Headers $h 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'; $sha=$b.commit.sha; if(-not $sha){throw 'No GitHub main SHA'}; $u=('https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/'+$sha+'/launch_price_marketing_farm_windows.ps1?sha='+$sha); Invoke-WebRequest -UseBasicParsing -Headers $h $u -OutFile '%TMPPS%'; Write-Host ('      GitHub main: '+$sha)"
if errorlevel 1 goto :failed

echo [2/4] Verifying bridge-key fix is present...
findstr /C:"Test-StarNetBridge" "%TMPPS%" >nul
if errorlevel 1 (
  echo [BLOCKED] Downloaded launcher does not contain the StarNet bridge-key repair.
  goto :failed
)
findstr /C:"authenticated /v1 bridge" "%TMPPS%" >nul
if errorlevel 1 (
  echo [BLOCKED] Downloaded launcher failed the bridge repair sanity check.
  goto :failed
)

echo [3/4] Installing repaired launcher...
if exist "%ROOT%\launch_price_marketing_farm_windows.ps1" copy /y "%ROOT%\launch_price_marketing_farm_windows.ps1" "%BACKUP%" >nul
copy /y "%TMPPS%" "%ROOT%\launch_price_marketing_farm_windows.ps1" >nul
if errorlevel 1 goto :failed
del /q "%TMPPS%" >nul 2>nul

echo [4/4] Starting repaired LIVE launcher...
echo The launcher will restart StarNet automatically ONLY if its /v1 key is stale.
echo.
call "%ROOT%\ULTRON_LIVE_WINDOWS.bat"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [BLOCKED] Live run exited with code %RC%.
  pause
)
exit /b %RC%

:failed
echo.
echo [FAILED] StarNet 401 repair did not complete.
echo No Ollama model or StarNet workspace was deleted.
pause
exit /b 1
