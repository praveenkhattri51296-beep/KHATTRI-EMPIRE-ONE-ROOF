@echo off
setlocal
cd /d "%~dp0"
where powershell.exe >nul 2>nul || (
  echo ERROR: Windows PowerShell is required.
  pause
  exit /b 2
)
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0control-center.ps1"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo Owner Secure Control Center V1.7 stopped with code %RC%.
  echo Nothing was silently marked complete.
  pause
)
exit /b %RC%
