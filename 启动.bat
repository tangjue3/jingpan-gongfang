@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 净盘工坊

set "PY="
if exist "C://Python312//python.exe" set "PY=C://Python312//python.exe"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    where py >nul 2>nul && set "PY=py"
)
if not defined PY (
    echo 没有找到 Python，请先安装 Python 3.9 或更新版本。
    pause
    exit /b 1
)

netstat -ano | findstr /R /C:"127.0.0.1:8765 .*LISTENING" >nul
if not errorlevel 1 (
    echo 净盘工坊已经在运行，正在打开浏览器...
    start "" http://127.0.0.1:8765/
    timeout /t 2 >nul
    exit /b 0
)

echo 正在启动净盘工坊，浏览器会自动打开...
"%PY%" "server\app.py"
echo.
echo 服务已停止。
pause
