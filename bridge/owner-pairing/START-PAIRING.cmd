@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
if not exist "%~dp0bridge_pair.py" (
  echo BLOCKED=Package incomplete. bridge_pair.py is missing next to this launcher.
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
set "KARG="
if not "%KIT%"=="" set "KARG=--kit-root "%KIT%""

echo ============================================================================
echo   KHATTRI SUPREME V1 - OWNER PAIRING (one-time, owner-only, zero network)
echo   Keep this folder OUTSIDE the installed kit. CMD only, no Admin, no install.
echo   Private key / pairing code / session token are NEVER printed or copied.
echo ============================================================================
echo.
echo   [1] Status (read-only, kuch nahi badalta)
echo   [2] Device key banao (ek baar) + fingerprint dikhao
echo   [3] Pairing request (one-time, 10 min)
echo   [4] Owner approval sign karo (owner-priv.pem path maangega)
echo   [5] Pairing confirm (ek baar)
echo   [6] Short-lived session token (max 15 min)
echo   [7] Revoke / unpair (fingerprint maangega)
echo.
set /p CHOICE="Step number: "
if "%CHOICE%"=="1" goto status
if "%CHOICE%"=="2" goto init
if "%CHOICE%"=="3" goto request
if "%CHOICE%"=="4" goto approve
if "%CHOICE%"=="5" goto confirm
if "%CHOICE%"=="6" goto session
if "%CHOICE%"=="7" goto revoke
echo BLOCKED=Unknown step.
pause
exit /b 2

:status
%PY% -I -B bridge_pair.py --status %KARG%
goto done

:init
%PY% -I -B bridge_pair.py --init
goto done

:request
%PY% -I -B bridge_pair.py --request %KARG%
goto done

:approve
set /p PRIV="Owner private key path (owner-priv.pem inside the UNLOCKED vault): "
set /p FP="Device fingerprint shown by step 3 (64 hex, spaces ok): "
%PY% -I -B bridge_pair.py --approve %KARG% --owner-priv "%PRIV%" --device-fingerprint "%FP%"
set "PRIV="
goto done

:confirm
%PY% -I -B bridge_pair.py --confirm %KARG%
goto done

:session
%PY% -I -B bridge_pair.py --session %KARG%
goto done

:revoke
set /p FP="Device fingerprint to revoke (64 hex, spaces ok): "
%PY% -I -B bridge_pair.py --revoke %KARG% --confirm-device-fingerprint "%FP%"
goto done

:done
echo.
echo Exit code %errorlevel%  (0 = OK, 2 = refused/blocked - nothing changed)
pause
exit /b %errorlevel%
