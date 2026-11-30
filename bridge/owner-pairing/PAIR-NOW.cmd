@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

if not exist "%~dp0pair_now.py" (
  echo BLOCKED=Package incomplete. pair_now.py is missing next to this launcher.
  pause
  exit /b 1
)

where py >nul 2>nul
if not errorlevel 1 (set "PY=py -3") else (
  where python >nul 2>nul
  if errorlevel 1 (
    echo BLOCKED=Python 3.11+ not found. Nothing was installed or changed.
    pause
    exit /b 1
  )
  set "PY=python"
)

set "KIT=%~1"
if "%KIT%"=="" (
  if exist "D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1" set "KIT=D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1"
  if exist "D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11" set "KIT=D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11"
)

%PY% -I -B pair_now.py "%KIT%"
set "RC=%errorlevel%"
echo.
echo Exit code %RC%  (0 = paired/already paired, 2 = refused/blocked - nothing changed)
pause
exit /b %RC%
