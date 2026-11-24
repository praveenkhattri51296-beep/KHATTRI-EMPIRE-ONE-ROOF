@echo off
chcp 65001 >nul
setlocal
set "KIT_DIR=D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11\"
if not exist "%KIT_DIR%VERSION.json" exit /b 2
set "RUNTIME_DIR=%KIT_DIR%runtime"

rem ============================================================================
rem  Applies ONE pending kit update right now (then exits).
rem
rem  The 1-START watchdog already runs the auto-updater every 300s, so this is
rem  only for recovery: if Drive shows a newer kit zip but the laptop did not
rem  pick it up, double-click this. It runs exactly one verified update pass:
rem
rem      auto_updater.py --once  (SHA-256 every file, staged self-check,
rem      backup + atomic swap, runtime/ untouched, rollback on failure)
rem
rem  The updater re-detects the local Google Drive Desktop source on each pass.
rem
rem  Read the AUTO_UPDATE_* lines it prints:
rem      APPLIED      a newer kit was swapped in. Close the 1-START window
rem                   and double-click 1-START again so the NEW sidecars run.
rem      UP_TO_DATE   nothing newer. You are current.
rem      NO_SYNC_DIR  Google Drive Desktop source was not detected.
rem                   Fix Drive Desktop sync; the next watchdog pass retries.
rem      NO_CANDIDATE the sync folder has no newer zip yet. Let Drive Desktop
rem                   finish syncing, then run this again.
rem      REFUSED      the candidate failed verification. Nothing changed.
rem                   Wait for sync to finish, then run this again.
rem
rem  Zero network: it reads only files Drive Desktop already synced to disk.
rem ============================================================================

echo ============================================================================
echo   KHATTRI APPLY-PENDING-UPDATE v11.13 - one verified update pass
echo   kit: %KIT_DIR%
echo ============================================================================

python --version >nul 2>&1
if errorlevel 1 (
  echo [KHATTRI-ERROR] Python not found on PATH. Install Python 3.11+ and tick "Add to PATH".
  pause
  goto :EOF
)

if not exist "%RUNTIME_DIR%" mkdir "%RUNTIME_DIR%"

if "%~1"=="" (
  echo --- auto-detect the Drive-synced kit source ---
  python -I -B "%KIT_DIR%app\scripts\auto_updater.py" --once --kit-root "%KIT_DIR%." --runtime "%RUNTIME_DIR%" > "%RUNTIME_DIR%\apply-once.log" 2>&1
  set "RC=%ERRORLEVEL%"
  type "%RUNTIME_DIR%\apply-once.log"
) else (
  echo --- one update pass, synced Drive source: %~1 ---
  python -I -B "%KIT_DIR%app\scripts\auto_updater.py" --once --kit-root "%KIT_DIR%." --runtime "%RUNTIME_DIR%" --sync-dir "%~1"
  set "RC=%ERRORLEVEL%"
)
echo.
if "%RC%"=="0" (
  echo [OK] rc=0. Read the AUTO_UPDATE_* lines above for APPLIED or UP_TO_DATE.
  echo If it says APPLIED: close the 1-START window, then double-click
  echo 1-START-LIVE-24X7-CORE-V11.cmd again so the new sidecars launch.
) else (
  echo [rc=%RC%] No update was applied. Read the AUTO_UPDATE_* lines above -
  echo NO_SYNC_DIR / NO_CANDIDATE / REFUSED each say what to do next.
)
pause
