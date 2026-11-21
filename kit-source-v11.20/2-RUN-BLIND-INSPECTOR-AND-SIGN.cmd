@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -I -B blind_inspector.py
pause
