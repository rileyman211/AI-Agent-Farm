@echo off
setlocal EnableExtensions
set "ROOT=F:\Documents\Ultron\ULTRON_CURRENT\src"
if not exist "%ROOT%\active_cash\APPLY_NOW.html" (
  echo [FAILED] Apply Now dashboard not found.
  echo Install the latest ULTRON offline hotfix first.
  pause
  exit /b 1
)
start "" "%ROOT%\active_cash\APPLY_NOW.html"
exit /b 0
