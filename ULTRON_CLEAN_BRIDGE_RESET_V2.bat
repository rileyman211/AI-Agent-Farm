@echo off
setlocal EnableExtensions
title ULTRON Clean Bridge Reset v2

echo ============================================================
echo ULTRON - CLEAN STARNET BRIDGE RESET V2
echo ============================================================
echo Stops only ULTRON port 8765 and StarNet port 8787,
echo installs the latest repaired live launcher, then starts both
echo with one shared /v1 bearer key.
echo Ollama on port 11434 and all station/workspace data are kept.
echo.

set "ROOT="
if exist "F:\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT if exist "%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src\runtime.py" set "ROOT=%USERPROFILE%\Documents\Ultron\ULTRON_CURRENT\src"
if not defined ROOT (
  echo [BLOCKED] Could not find ULTRON_CURRENT\src.
  pause
  exit /b 2
)

echo [1/5] Stopping stale local bridge listeners only...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$ports=8765,8787; foreach($port in $ports){$rows=Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue; foreach($row in $rows){if([int]$row.OwningProcess -gt 0){Write-Host ('      stopping PID '+$row.OwningProcess+' on port '+$port); Stop-Process -Id ([int]$row.OwningProcess) -Force -ErrorAction SilentlyContinue}}}; Start-Sleep -Milliseconds 900"
if errorlevel 1 goto :failed

set "TMPPS=%TEMP%\launch_price_marketing_farm_windows.ps1"
del /q "%TMPPS%" >nul 2>nul

echo [2/5] Downloading latest repaired live launcher...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$h=@{'Cache-Control'='no-cache';'Pragma'='no-cache'}; $b=Invoke-RestMethod -Headers $h 'https://api.github.com/repos/rileyman211/AI-Agent-Farm/branches/main'; $sha=$b.commit.sha; if(-not $sha){throw 'No GitHub main SHA'}; $u=('https://raw.githubusercontent.com/rileyman211/AI-Agent-Farm/'+$sha+'/launch_price_marketing_farm_windows.ps1?sha='+$sha); Invoke-WebRequest -UseBasicParsing -Headers $h $u -OutFile '%TMPPS%'; Write-Host ('      GitHub main: '+$sha)"
if errorlevel 1 goto :failed

echo [3/5] Verifying both bridge fixes are present...
findstr /C:"Test-StarNetBridge" "%TMPPS%" >nul
if errorlevel 1 goto :badbuild
findstr /C:"Stopping stale ULTRON listener on port 8765 before bridge relaunch" "%TMPPS%" >nul
if errorlevel 1 goto :badbuild

echo [4/5] Installing repaired launcher...
copy /y "%TMPPS%" "%ROOT%\launch_price_marketing_farm_windows.ps1" >nul
if errorlevel 1 goto :failed
del /q "%TMPPS%" >nul 2>nul

echo [5/5] Starting StarNet + ULTRON with one shared bridge key...
echo.
call "%ROOT%\ULTRON_LIVE_WINDOWS.bat"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [BLOCKED] Clean bridge launch exited with code %RC%.
  echo Read the final error above.
  pause
)
exit /b %RC%

:badbuild
echo [BLOCKED] GitHub launcher does not contain the complete bridge reset fix yet.
goto :failed

:failed
echo.
echo [FAILED] Clean bridge reset did not complete.
echo Ollama models and StarNet workspace were not deleted.
pause
exit /b 1
