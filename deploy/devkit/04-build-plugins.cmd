@echo off
setlocal
cd /d "%~dp0"
call "%~dp0_offline\env.cmd"

echo [1/3] Rebuilding @dsh-web/ui offline...
node deploy\instance\ui-kit\build.mjs
if errorlevel 1 goto failed

echo [2/3] Rebuilding 4 DSH client plugins offline...
node deploy\instance\plugins\build.mjs
if errorlevel 1 goto failed

echo [3/3] Running Qingheng UI lint...
node tools\ui-lint.mjs deploy\instance\plugins deploy\instance\ui-kit\src deploy\platform\app\ops_ui
if errorlevel 1 goto failed

echo.
echo [OK] All UI packages and client plugins rebuilt and verified offline.
exit /b 0

:failed
echo.
echo [FAILED] Offline UI plugin build failed.
if not defined DSH_NONINTERACTIVE pause
exit /b 1
