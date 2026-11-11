@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Unfortunately Human V5 Launcher
color 0B
echo ============================================================
echo  UNFORTUNATELY HUMAN V5 LAUNCHER STARTED
echo  Fresh-folder permission recovery is enabled.
echo  Do not type commands. Follow only the Google browser windows.
echo ============================================================
if not exist "%~dp0install.ps1" (
  color 0C
  echo ERROR: install.ps1 is missing. Extract the complete ZIP first.
  pause
  exit /b 1
)
start "Unfortunately Human Safe Setup V5" powershell.exe -STA -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
if errorlevel 1 (
  color 0C
  echo ERROR: Windows could not open PowerShell.
  pause
  exit /b 1
)
timeout /t 3 /nobreak >nul
exit /b 0
