@echo off
setlocal
cd /d "%~dp0"
call "%~dp0_offline\env.cmd"

if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Please run 01-setup.cmd first.
  if not defined DSH_NONINTERACTIVE pause
  exit /b 1
)

"%~dp0.venv\Scripts\python.exe" tools\verify.py fast %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [FAILED] verify.py fast exited with code %RC%.
  if not defined DSH_NONINTERACTIVE pause
  exit /b %RC%
)
echo.
echo [OK] All offline verification checks passed.
exit /b 0
