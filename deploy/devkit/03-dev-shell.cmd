@echo off
cd /d "%~dp0"
call "%~dp0_offline\env.cmd"
echo [渝电小信 内网离线开发终端]
echo Python: %VIRTUAL_ENV%\Scripts\python.exe
echo Node:   %DSH_OFFLINE_DIR%\node\node.exe
echo esbuild:%ESBUILD_BIN%
echo 常用命令: python tools\verify.py fast  ^|  pytest  ^|  ruff check deploy tests tools
echo.
cmd /d /k
