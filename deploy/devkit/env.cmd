@echo off
set "DSH_OFFLINE_DIR=%~dp0"
if "%DSH_OFFLINE_DIR:~-1%"=="\" set "DSH_OFFLINE_DIR=%DSH_OFFLINE_DIR:~0,-1%"
for %%I in ("%DSH_OFFLINE_DIR%\..") do set "DSH_REPO_ROOT=%%~fI"

set "PATH=%DSH_REPO_ROOT%\.venv\Scripts;%DSH_OFFLINE_DIR%\python;%DSH_OFFLINE_DIR%\python\Scripts;%DSH_OFFLINE_DIR%\node;%DSH_OFFLINE_DIR%\tools;%PATH%"
set "VIRTUAL_ENV=%DSH_REPO_ROOT%\.venv"
set "PYTHONHOME="
set "PYTHONUTF8=1"
set "PIP_NO_INDEX=1"
set "PIP_FIND_LINKS=%DSH_OFFLINE_DIR%\wheelhouse"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
set "npm_config_offline=true"
set "npm_config_update_notifier=false"
set "DSH_TELEMETRY_DISABLED=1"
if exist "%DSH_OFFLINE_DIR%\esbuild\node_modules\@esbuild\win32-x64\esbuild.exe" (
  set "ESBUILD_BIN=%DSH_OFFLINE_DIR%\esbuild\node_modules\@esbuild\win32-x64\esbuild.exe"
)
