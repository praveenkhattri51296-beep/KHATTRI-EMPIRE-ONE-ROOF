@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Owner Guardian V2
color 0B
echo ============================================================
echo  OWNER GUARDIAN V2 - SAFE AUTOMATION SETUP
echo  No Administrator mode. No personal-file cleanup.
echo ============================================================
if not exist "%~dp0install.ps1" (
  color 0C
  echo ERROR: install.ps1 is missing. Extract the complete ZIP first.
  pause
  exit /b 1
)
powershell.exe -STA -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
set "rc=%errorlevel%"
if not "%rc%"=="0" (
  color 0C
  echo Guardian stopped safely. Read the visible report.
  pause
)
exit /b %rc%
