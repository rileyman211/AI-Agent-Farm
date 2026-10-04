@echo off
setlocal
cd /d "%~dp0"
call ULTRON_PYTHON_WINDOWS.bat
if errorlevel 1 (
  echo [BLOCKED] A working Python runtime is required for the operator cockpit.
  pause
  exit /b 1
)
:menu
cls
echo ULTRON v0.50 OPERATOR COCKPIT
echo =============================
echo P. Daily operator plan
echo 1. Unified launch preflight
echo 2. Operator launch runbook
echo 3. External evidence guide
echo 4. List hashed evidence vault
echo 5. Integrity audit details
echo 6. Prioritized action queue
echo 7. Launch readiness brief
echo 8. Full local doctor
echo 9. Local farm status
echo A. Review evidence before 30-day expiry
echo B. Create verified backup
echo C. Sync evidence renewal tasks
echo D. Show evidence renewal queue
echo E. Evidence renewal action brief
echo S. Start ULTRON
echo R. Recovery console
echo 0. Exit
echo.
set /p choice=Choose 0-9, A-E, P, S, or R:
if /I "%choice%"=="P" %PYTHON_CMD% ultron_operator.py daily-plan
if "%choice%"=="1" %PYTHON_CMD% ultron_operator.py preflight
if "%choice%"=="2" %PYTHON_CMD% ultron_operator.py runbook
if "%choice%"=="3" %PYTHON_CMD% ultron_operator.py evidence-guide
if "%choice%"=="4" %PYTHON_CMD% ultron_operator.py evidence-list
if "%choice%"=="5" %PYTHON_CMD% ultron_operator.py audit
if "%choice%"=="6" %PYTHON_CMD% ultron_operator.py queue
if "%choice%"=="7" %PYTHON_CMD% ultron_operator.py brief
if "%choice%"=="8" %PYTHON_CMD% ultron_operator.py doctor
if "%choice%"=="9" %PYTHON_CMD% ultron_operator.py status
if /I "%choice%"=="A" %PYTHON_CMD% ultron_operator.py evidence-review --max-age-days 21
if /I "%choice%"=="B" %PYTHON_CMD% ultron_operator.py backup
if /I "%choice%"=="C" %PYTHON_CMD% ultron_operator.py evidence-renewal-sync
if /I "%choice%"=="D" %PYTHON_CMD% ultron_operator.py evidence-renewal-queue
if /I "%choice%"=="E" %PYTHON_CMD% ultron_operator.py evidence-renewal-brief
if /I "%choice%"=="S" call ULTRON_START_WINDOWS.bat
if /I "%choice%"=="R" call ULTRON_RECOVER_WINDOWS.bat
if "%choice%"=="0" exit /b 0
echo.
pause
goto menu