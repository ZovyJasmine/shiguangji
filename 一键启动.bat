@echo off
chcp 936 >nul
title 拾光机 - 一键启动
pushd "%~dp0shiguangji-app\backend"

echo ==================================================
echo   拾光机 Shiguangji - 本地启动
echo ==================================================
echo.

where python >nul 2>nul
if errorlevel 1 goto nopython

if exist ".venv\Scripts\python.exe" goto checkenv

echo [1/3] 首次运行，正在创建独立运行环境 .venv ...
goto makevenv

:checkenv
rem 环境可能是从别的电脑拷来的（里面的 python.exe 指向一台不存在的基础解释器），
rem 那种情况直接 import 就会失败 —— 失败就重建，别让人对着「启动不了」发呆。
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, PIL, imageio_ffmpeg" >nul 2>nul
if not errorlevel 1 goto run
echo [1/3] 现有运行环境用不了（可能来自别的电脑），正在重建 ...
rmdir /s /q .venv 2>nul

:makevenv
python -m venv .venv
if errorlevel 1 goto fail

echo [2/3] 正在安装依赖，约 1-3 分钟，请勿关闭本窗口 ...
".venv\Scripts\python.exe" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if not errorlevel 1 goto run
echo.
echo       国内镜像没连上，改用官方源重试 ...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail

:run
echo [3/3] 正在启动服务 ...
echo       本机访问：http://127.0.0.1:8000    口令：请查看 backend\.env
echo       关闭本窗口 = 停止服务
echo.
start "" http://127.0.0.1:8000
".venv\Scripts\python.exe" server.py
echo.
echo 服务已停止。
pause
popd
exit /b 0

:nopython
echo [错误] 没有检测到 Python。
echo.
echo 请先安装 Python 3.10 或更高版本：https://www.python.org/downloads/
echo 安装时务必勾选 "Add Python to PATH"，装完重开本窗口再试。
echo.
pause
popd
exit /b 1

:fail
echo.
echo [失败] 依赖安装没有成功，请检查网络后重新双击本文件。
echo        也可以手动执行：
echo          cd shiguangji-app\backend
echo          python -m venv .venv
echo          .venv\Scripts\python.exe -m pip install -r requirements.txt
echo.
pause
popd
exit /b 1
