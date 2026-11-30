@echo off
setlocal
cd /d "%~dp0"

rem Owner-only. Reads ONLY the .pub file. Never reads or prints the private key.
rem No network call. No Administrator rights.

set "IDDIR=%USERPROFILE%\.owner-pairing-identity"
set "PUBFILE=%IDDIR%\owner-identity-ed25519.pub"
set "OUTFILE=%USERPROFILE%\Downloads\owner-pairing-fingerprint.txt"

if not exist "%PUBFILE%" (
  echo BLOCKED=No public key found at:
  echo   %PUBFILE%
  echo Run 1-GENERATE-LOCAL-IDENTITY.cmd first.
  goto blocked
)

where ssh-keygen >nul 2>nul
if errorlevel 1 (
  echo BLOCKED=ssh-keygen was not found. See README-OWNER-PAIRING.md.
  goto blocked
)

echo This is the PUBLIC key fingerprint only. It is not a secret.
echo.
ssh-keygen -lf "%PUBFILE%" -E sha256 > "%OUTFILE%"
if errorlevel 1 (
  echo BLOCKED=Could not compute the fingerprint.
  goto blocked
)

type "%OUTFILE%"
echo.
echo READY=Fingerprint saved to:
echo   %OUTFILE%
echo Copy this fingerprint text only (never the .pub or private key files)
echo back to the assistant so it can be pinned as the trust anchor.
notepad "%OUTFILE%"
echo Press any key to close this window.
pause >nul
exit /b 0

:blocked
echo.
echo Press any key to close this window.
pause >nul
exit /b 1
