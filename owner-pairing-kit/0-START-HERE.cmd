@echo off
setlocal
cd /d "%~dp0"

rem One-tap wrapper. It does nothing by itself except call the two existing,
rem already-reviewed scripts in order, then stop. No new capability is added
rem here: no network call, no Administrator rights, no install, no autostart,
rem and the private key is still never displayed, copied, or uploaded.

set "PUBFILE=%USERPROFILE%\.owner-pairing-identity\owner-identity-ed25519.pub"

echo KHATTRI SUPREME V1 - Owner Pairing - One Tap
echo This window will run two steps for you, one after another:
echo   1) Create your local identity (only if one does not already exist)
echo   2) Show its public fingerprint, so you can copy it back
echo.
echo Nothing is sent anywhere. Just watch this window until it says DONE.
echo.

call "1-GENERATE-LOCAL-IDENTITY.cmd"

if not exist "%PUBFILE%" (
  echo.
  echo STOPPED=No identity exists yet. Scroll up to see why step 1 stopped,
  echo then fix that and double-click this file again.
  goto blocked
)

call "2-SHOW-FINGERPRINT-ONLY.cmd"

echo.
echo DONE=Copy the fingerprint text shown above and send it back to the
echo assistant. That is the only thing you need to do now.
echo Press any key to close this window.
pause >nul
exit /b 0

:blocked
echo Press any key to close this window.
pause >nul
exit /b 1
