@echo off
chcp 65001 >nul
cd /d "%~dp0"
python launcher_app.py
pause
