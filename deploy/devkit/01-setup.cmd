@echo off
setlocal
cd /d "%~dp0"
call "%~dp0_offline\env.cmd"

echo [1/4] Checking bundled runtimes (Python 3.12 + Node 22 + esbuild)...
"%~dp0_offline\python\python.exe" --version
if errorlevel 1 goto failed
"%~dp0_offline\node\node.exe" --version
if errorlevel 1 goto failed
if not exist "%ESBUILD_BIN%" (
  echo [ERROR] Bundled esbuild.exe missing: %ESBUILD_BIN%
  goto failed
)
"%ESBUILD_BIN%" --version
if errorlevel 1 goto failed

echo [2/4] Creating local virtual environment (.venv) offline...
if exist "%~dp0.venv" rmdir /s /q "%~dp0.venv"
"%~dp0_offline\python\python.exe" -m venv "%~dp0.venv"
if errorlevel 1 goto failed
copy /y "%~dp0.venv\Scripts\python.exe" "%~dp0.venv\Scripts\python3.exe" >nul

echo [3/4] Installing all Python dev/platform/test wheels offline...
if exist "%~dp0_offline\tools\uv.exe" (
  "%~dp0_offline\tools\uv.exe" pip install --python "%~dp0.venv\Scripts\python.exe" --offline --no-index --find-links "%~dp0_offline\wheelhouse" -r "%~dp0_offline\requirements-devkit.txt"
) else (
  "%~dp0.venv\Scripts\python.exe" -m pip install --no-index --find-links "%~dp0_offline\wheelhouse" -r "%~dp0_offline\requirements-devkit.txt"
)
if errorlevel 1 goto failed

echo [4/4] Verifying offline toolchain (pytest + ruff + FastAPI)...
"%~dp0.venv\Scripts\python.exe" -m pytest --version
if errorlevel 1 goto failed
"%~dp0.venv\Scripts\python.exe" -m ruff --version
if errorlevel 1 goto failed
"%~dp0.venv\Scripts\python.exe" -c "import fastapi, sqlalchemy, alembic, docx, pptx, openpyxl, pandas, yaml; print('Python dev dependencies OK')"
if errorlevel 1 goto failed

echo.
echo [OK] Offline intranet dev environment is ready!
echo      - Run 02-verify.cmd to run the full fast gate (ruff + ui-lint + repo-check + pytest)
echo      - Run 04-build-plugins.cmd to rebuild @dsh-web/ui and frontend plugins offline
echo      - Run 03-dev-shell.cmd to open a preconfigured dev terminal
exit /b 0

:failed
echo.
echo [FAILED] Offline setup failed. See the error output above.
if not defined DSH_NONINTERACTIVE pause
exit /b 1
