@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Unfortunately Human V6 Launcher
color 0B
echo ============================================================
echo  UNFORTUNATELY HUMAN V6 LAUNCHER STARTED
echo  Secure native-error recovery is enabled.
echo  Do not type commands. Follow only visible dialogs/browser.
echo ============================================================
if not exist "%~dp0install.ps1" (
  color 0C
  echo ERROR: install.ps1 is missing. Extract the complete ZIP first.
  pause
  exit /b 1
)
powershell.exe -STA -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
set "setupCode=%errorlevel%"
if not "%setupCode%"=="0" (
  color 0C
  echo.
  echo SETUP STOPPED SAFELY. No YouTube write was attempted and no task was enabled.
  echo This window is intentionally staying open so the error cannot disappear.
  echo Press any key only after reading the V6 error dialog/report.
  pause >nul
)
exit /b %setupCode%
