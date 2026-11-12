@echo off
cd /d "%~dp0"
title Unfortunately Human V8 Diagnostic Run
powershell.exe -STA -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
set "setupCode=%errorlevel%"
if not "%setupCode%"=="0" echo SETUP STOPPED SAFELY. No YouTube write was attempted and no task was enabled.
echo.
echo Press any key to close.
pause >nul
exit /b %setupCode%
