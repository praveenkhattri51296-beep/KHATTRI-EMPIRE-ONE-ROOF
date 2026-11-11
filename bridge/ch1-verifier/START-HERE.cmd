@echo off
setlocal
title Unfortunately Human V4 Launcher
color 0B
echo ============================================================
echo  UNFORTUNATELY HUMAN V4 LAUNCHER STARTED
echo  Opening the safe read-only setup in a visible window...
echo ============================================================
if not exist "%~dp0install.ps1" (
  color 0C
  echo ERROR: install.ps1 is missing. Extract the complete ZIP first.
  pause
  exit /b 1
)
start "Unfortunately Human Safe Setup V4" powershell.exe -NoExit -STA -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
if errorlevel 1 (
  color 0C
  echo ERROR: Windows could not open PowerShell.
  pause
  exit /b 1
)
timeout /t 3 /nobreak >nul
exit /b 0
