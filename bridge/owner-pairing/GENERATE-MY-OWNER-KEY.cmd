@echo off
setlocal EnableExtensions
chcp 65001 >nul

echo ============================================================================
echo   KHATTRI SUPREME V1 - CREATE YOUR OWN OWNER KEY (one-time, one double-click)
echo   This makes a brand-new key pair that only YOU hold. Nothing is sent
echo   anywhere by this script. Your private key never leaves this computer.
echo ============================================================================
echo.

rem Find OpenSSL (same auto-detect as PAIR-NOW.cmd).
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
  echo BLOCKED=OpenSSL not found on this computer. Install Git for Windows once, then double-click this file again.
  pause
  exit /b 1
)

rem Save OUTSIDE any Google Drive / Dropbox synced folder, in the Windows
rem user profile, so it never gets uploaded anywhere automatically.
set "VAULT=%USERPROFILE%\.khattri-owner-key"
if not exist "%VAULT%" mkdir "%VAULT%"

if exist "%VAULT%\owner-priv.pem" (
  echo A key already exists at:
  echo   %VAULT%\owner-priv.pem
  echo.
  echo If you want a brand-new one instead, delete that file first, then run this again.
  echo Showing your EXISTING public key below so you can send it:
  echo.
  goto show_pub
)

echo Generating your private key... (saved only on THIS computer, never shown)
openssl genpkey -algorithm ed25519 -out "%VAULT%\owner-priv.pem"
if errorlevel 1 (
  echo BLOCKED=Key generation failed. Nothing was created.
  pause
  exit /b 1
)

echo Generating your public key...
openssl pkey -in "%VAULT%\owner-priv.pem" -pubout -out "%VAULT%\owner-pub.pem"
if errorlevel 1 (
  echo BLOCKED=Public key export failed.
  pause
  exit /b 1
)

:show_pub
echo.
echo ============================================================================
echo   DONE. Your private key is saved ONLY here (never move this into
echo   Google Drive, Dropbox, or any synced folder):
echo     %VAULT%\owner-priv.pem
echo.
echo   Copy the PUBLIC key text below (this one is safe to share/screenshot)
echo   and send it back:
echo ============================================================================
echo.
type "%VAULT%\owner-pub.pem"
echo.
echo ============================================================================
echo   Next step: run PAIR-NOW.cmd and, when it asks for your private key path,
echo   type exactly:  %VAULT%\owner-priv.pem
echo ============================================================================
pause
exit /b 0
