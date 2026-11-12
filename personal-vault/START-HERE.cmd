@echo off
setlocal EnableExtensions DisableDelayedExpansion
title OWNER SECURE VAULT V2
color 0B
cd /d "%~dp0"
echo ==============================================================
echo   OWNER SECURE VAULT V2 - VISIBLE GUI
echo   No passphrase is accepted in this command window.
echo   Create + verify + real test restore run as one safe workflow.
echo ==============================================================
where node.exe >nul 2>nul
if errorlevel 1 (
  color 0C
  echo ERROR: Official Node.js LTS is required and was not found.
  pause
  exit /b 2
)
if not exist "%~dp0vault-gui.ps1" (
  color 0C
  echo ERROR: vault-gui.ps1 is missing. Extract the complete V2 ZIP first.
  pause
  exit /b 2
)
powershell.exe -STA -NoProfile -ExecutionPolicy Bypass -File "%~dp0vault-gui.ps1"
set "vaultCode=%errorlevel%"
if not "%vaultCode%"=="0" (
  color 0C
  echo.
  echo VAULT SETUP STOPPED SAFELY. No originals were deleted.
  echo This window stays open so the error cannot disappear.
  pause
)
exit /b %vaultCode%
