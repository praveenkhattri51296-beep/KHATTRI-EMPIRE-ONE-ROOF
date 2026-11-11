@echo off
cd /d "%~dp0"
powershell.exe -STA -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
if errorlevel 1 echo SETUP STOPPED SAFELY. No YouTube write was attempted and no task was enabled.
echo.
echo Press any key to close.
pause >nul
