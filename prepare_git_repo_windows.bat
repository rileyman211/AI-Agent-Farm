@echo off
cd /d "%~dp0"
where git >nul 2>nul
if errorlevel 1 (
  echo Git is not installed. Nothing was changed.
  pause
  exit /b 1
)
if not exist .git git init -b main

git add .
git status

echo.
echo V0.8 is staged locally. If a remote is not configured, no upload occurs.
echo See docs\GITHUB_HANDOFF.md for the exact push commands.
pause