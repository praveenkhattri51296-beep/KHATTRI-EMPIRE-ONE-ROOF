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

rem Auto-find OpenSSL if it is not already on PATH. This only widens THIS
rem window's search path to common, already-installed locations (Git for
rem Windows, standard OpenSSL installers). It never installs anything and
rem never touches the system-wide PATH.
where openssl >nul 2>nul
if errorlevel 1 (
  for %%P in (
    "%ProgramFiles%\Git\usr\bin"
    "%ProgramFiles%\Git\mingw64\bin"
    "%ProgramFiles(x86)%\Git\usr\bin"
    "%ProgramFiles(x86)%\Git\mingw64\bin"
    "%LocalAppData%\Programs\Git\usr\bin"
    "%ProgramFiles%\OpenSSL-Win64\bin"
    "%ProgramFiles%\OpenSSL-Win32\bin"
    "%ProgramFiles%\OpenSSL\bin"
    "C:\msys64\usr\bin"
    "C:\msys64\mingw64\bin"
  ) do (
    if exist "%%~P\openssl.exe" set "PATH=%PATH%;%%~P"
  )
)
where openssl >nul 2>nul
if errorlevel 1 (
  echo BLOCKED=OpenSSL not found anywhere on this computer. Install it once ^(e.g. Git for Windows, which already includes it^), then double-click this file again. Nothing was changed.
  pause
  exit /b 1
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
