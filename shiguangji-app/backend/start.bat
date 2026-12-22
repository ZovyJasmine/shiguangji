@echo off
chcp 65001 >nul
title Shiguangji backend
cd /d "%~dp0"
echo Starting Shiguangji at http://127.0.0.1:8000 ...
python server.py
if errorlevel 1 pause
