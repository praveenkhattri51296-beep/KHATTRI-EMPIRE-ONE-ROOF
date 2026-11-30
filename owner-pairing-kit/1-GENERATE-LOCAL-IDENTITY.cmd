@echo off
setlocal
cd /d "%~dp0"

rem Owner-only, fully offline, local Ed25519 identity generation.
rem No network call. No Administrator rights. No install. No autostart.

set "IDDIR=%USERPROFILE%\.owner-pairing-identity"
set "KEYFILE=%IDDIR%\owner-identity-ed25519"

where ssh-keygen >nul 2>nul
if errorlevel 1 (
  echo BLOCKED=ssh-keygen was not found.
  echo This script uses only the OpenSSH Client that ships with Windows 10/11.
  echo Turn it on yourself: Settings, Apps, Optional Features, Add a feature,
  echo "OpenSSH Client". Nothing is installed or changed by this script.
  goto blocked
)

if exist "%KEYFILE%" (
  echo BLOCKED=An identity already exists at:
  echo   %KEYFILE%
  echo This script never overwrites an existing identity.
  echo Remove that file yourself first if you intend to replace it, then
  echo re-run this script.
  goto blocked
)

if not exist "%IDDIR%" mkdir "%IDDIR%"

echo Generating a local Ed25519 keypair. No network access is used.
ssh-keygen -t ed25519 -N "" -C "owner-pairing-identity" -f "%KEYFILE%"
if errorlevel 1 (
  echo BLOCKED=Key generation failed. Nothing was uploaded or transmitted.
  goto blocked
)

echo.
echo READY=A local identity was created at:
echo   %KEYFILE%           (private key - never share, never upload, never paste)
echo   %KEYFILE%.pub        (public key - safe to share its fingerprint only)
echo.
echo Next: double-click 2-SHOW-FINGERPRINT-ONLY.cmd
echo Press any key to close this window.
pause >nul
exit /b 0

:blocked
echo.
echo Press any key to close this window.
pause >nul
exit /b 1
