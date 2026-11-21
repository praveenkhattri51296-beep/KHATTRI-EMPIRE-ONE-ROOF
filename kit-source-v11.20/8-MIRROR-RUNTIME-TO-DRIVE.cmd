@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
set "KIT_DIR=%~dp0"
set "SRC=%KIT_DIR%runtime"
set "PY=python"
set "API=http://127.0.0.1:8090/livez"

rem ============================================================================
rem  Copies runtime\heartbeat.json + runtime\khattri_v11_ledger.jsonl into your
rem  Google Drive Desktop synced folder every 60s, so Drive shows the LIVE cycle
rem  instead of freezing at the last file someone uploaded by hand.
rem
rem  The Drive folder is AUTO-DETECTED (registry + My Drive on every drive
rem  letter), then the telemetry SUBFOLDER inside it (runtime /
rem  KHATTRI-BLIND-OUTPUT holding heartbeat.json) - never the My Drive root.
rem  Canonical live folder: 1uHhr6rudqBtoHv7LlWy46UWLcED37s1F
rem
rem  Override the destination any time by passing it as the first argument:
rem      8-MIRROR-RUNTIME-TO-DRIVE.cmd "G:\My Drive\KHATTRI-LIVE"
rem
rem  It COPIES ONLY. Never deletes, never touches the source, never copies a
rem  token or .pem, makes zero network calls. Drive Desktop does the uploading.
rem ============================================================================

echo ============================================================================
echo   KHATTRI RUNTIME MIRROR v11.13
echo   source: %SRC%
echo ============================================================================

python --version >nul 2>&1
if errorlevel 1 (
  echo [KHATTRI-ERROR] Python not found on PATH. Install Python 3.11+ and tick "Add to PATH".
  pause
  goto :EOF
)

if not exist "%SRC%" (
  echo [KHATTRI-ERROR] No runtime folder at %SRC%
  echo [KHATTRI-ERROR] Start 1-START-LIVE-24X7-CORE-V11.cmd first and let it run one cycle.
  pause
  goto :EOF
)

echo --- detection preview ---
python -I -B "%KIT_DIR%app\scripts\laptop_runtime_mirror.py" --detect-only
echo.

if "%~1"=="" (
  echo --- watching, auto-detected destination ---
  python -I -B "%KIT_DIR%app\scripts\laptop_runtime_mirror.py" --watch --interval 60 --source-dir "%SRC%"
) else (
  echo --- watching, destination: %~1 ---
  python -I -B "%KIT_DIR%app\scripts\laptop_runtime_mirror.py" --watch --interval 60 --source-dir "%SRC%" --dest-dir "%~1"
)

echo.
echo [KHATTRI-MIRROR] Stopped. Read the last lines above: MIRROR_COPIED /
echo [KHATTRI-MIRROR] MIRROR_UNCHANGED, or MIRROR_REFUSED with the exact reason.
pause
