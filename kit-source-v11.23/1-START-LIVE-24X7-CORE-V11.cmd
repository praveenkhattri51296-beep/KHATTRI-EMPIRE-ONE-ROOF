@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
rem --- v11.42: repair the ONE canonical root as a junction before any guard ---
python -I -B "%~dp0app\scripts\core_supervisor.py" --alias-only > "%TEMP%\khattri-core-alias.log" 2>&1
rem Canonical install root. Python resolves the D: junction before update writes.
set "KIT_DIR=D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1\"
if not exist "%KIT_DIR%VERSION.json" (
  echo [KHATTRI-ERROR] Canonical kit missing: %KIT_DIR%
  echo Extract the verified release into the canonical D: folder before first start.
  exit /b 2
)
set "APP_DIR=%KIT_DIR%app"
set "RUNTIME_DIR=%KIT_DIR%runtime"
set "SCRATCH_DIR=%RUNTIME_DIR%\scratch"
set "LEDGER_FILE=%RUNTIME_DIR%\khattri_v11_ledger.jsonl"
set "HB_FILE=%RUNTIME_DIR%\heartbeat.json"
set "SAFE_SIGN_DIR=%KIT_DIR%\KHATTRI-BLIND-OUTPUT\SAFE-UPLOAD-TO-DRIVE"
rem --- v11.42: keep logon + 5-minute keep-alive tasks self-registered ---
python -I -B "%APP_DIR%\scripts\core_supervisor.py" --autostart-only > "%RUNTIME_DIR%\core-autostart.log" 2>&1

if not exist "%SCRATCH_DIR%" mkdir "%SCRATCH_DIR%"

rem --- v11.26 Zero-Manual Signature & State Carry-Over + PWA Live Status ---
rem --- Carry over Owner Ed25519 signature bundle + valid runtime state from ---
rem --- any prior Khattri-Sovereign-Core-v11* folder on D: or G: so owner_signature_bound ---
rem --- never resets to false across kit swaps. ---
set "SIG_CARRIED=0"
for %%D in (D G) do (
  for /d %%P in ("%%D:\Khatri-Sovereign-Core-v11*" "D:\Khattri-Sovereign-Core-v11*" "%%D:\Khatri-Sovereign-Core-v11.16*" "%%D:\Khattri-Sovereign-Core-v11.16*") do (
    if exist "%%P\KHATTRI-BLIND-OUTPUT\SAFE-UPLOAD-TO-DRIVE\owner-pub.pem" (
      if not exist "%SAFE_SIGN_DIR%\owner-pub.pem" (
        if not exist "%SAFE_SIGN_DIR%" mkdir "%SAFE_SIGN_DIR%"
        copy "%%P\KHATTRI-BLIND-OUTPUT\SAFE-UPLOAD-TO-DRIVE\owner-pub.pem" "%SAFE_SIGN_DIR%\owner-pub.pem" >nul
        set "SIG_CARRIED=1"
      )
    )
    if exist "%%P\KHATTRI-BLIND-OUTPUT\SAFE-UPLOAD-TO-DRIVE\owner-attestation.json" (
      if not exist "%SAFE_SIGN_DIR%\owner-attestation.json" (
        if not exist "%SAFE_SIGN_DIR%" mkdir "%SAFE_SIGN_DIR%"
        copy "%%P\KHATTRI-BLIND-OUTPUT\SAFE-UPLOAD-TO-DRIVE\owner-attestation.json" "%SAFE_SIGN_DIR%\owner-attestation.json" >nul
        set "SIG_CARRIED=1"
      )
    )
    if exist "%%P\KHATTRI-BLIND-OUTPUT\SAFE-UPLOAD-TO-DRIVE\owner-attestation.sig" (
      if not exist "%SAFE_SIGN_DIR%\owner-attestation.sig" (
        if not exist "%SAFE_SIGN_DIR%" mkdir "%SAFE_SIGN_DIR%"
        copy "%%P\KHATTRI-BLIND-OUTPUT\SAFE-UPLOAD-TO-DRIVE\owner-attestation.sig" "%SAFE_SIGN_DIR%\owner-attestation.sig" >nul
        set "SIG_CARRIED=1"
      )
    )
    if exist "%%P\KHATTRI-BLIND-OUTPUT\SAFE-UPLOAD-TO-DRIVE\blind-manifest.json" (
      if not exist "%SAFE_SIGN_DIR%\blind-manifest.json" (
        if not exist "%SAFE_SIGN_DIR%" mkdir "%SAFE_SIGN_DIR%"
        copy "%%P\KHATTRI-BLIND-OUTPUT\SAFE-UPLOAD-TO-DRIVE\blind-manifest.json" "%SAFE_SIGN_DIR%\blind-manifest.json" >nul
        set "SIG_CARRIED=1"
      )
    )
  )
)
if "%SIG_CARRIED%"=="1" (
  echo [KHATTRI-BOOT] Owner signature bundle carried over from prior kit folder.
) else (
  echo [KHATTRI-BOOT] No prior kit signature bundle found (first boot or clean slate).
)

rem --- Carry over valid runtime state (heartbeat, sidecar epoch, kit version) ---
rem --- from any prior kit folder so sidecars don't need to be re-spawned from ---
rem --- scratch on every swap. ---
set "STATE_CARRIED=0"
for %%D in (D G) do (
  for /d %%P in ("%%D:\Khatri-Sovereign-Core-v11*" "D:\Khattri-Sovereign-Core-v11*" "%%D:\Khatri-Sovereign-Core-v11.16*" "%%D:\Khattri-Sovereign-Core-v11.16*") do (
    if exist "%%P\runtime\heartbeat.json" (
      if not exist "%RUNTIME_DIR%\heartbeat.json" (
        if not exist "%RUNTIME_DIR%" mkdir "%RUNTIME_DIR%"
        copy "%%P\runtime\heartbeat.json" "%RUNTIME_DIR%\heartbeat.json" >nul
        set "STATE_CARRIED=1"
      )
    )
    if exist "%%P\runtime\SIDECAR-EPOCH.json" (
      if not exist "%RUNTIME_DIR%\SIDECAR-EPOCH.json" (
        if not exist "%RUNTIME_DIR%" mkdir "%RUNTIME_DIR%"
        copy "%%P\runtime\SIDECAR-EPOCH.json" "%RUNTIME_DIR%\SIDECAR-EPOCH.json" >nul
        set "STATE_CARRIED=1"
      )
    )
  )
)
if "%STATE_CARRIED%"=="1" (
  echo [KHATTRI-BOOT] Runtime state carried over from prior kit folder.
) else (
  echo [KHATTRI-BOOT] No prior kit runtime state found (first boot or clean slate).
)

set "EXTRA_ARGS="
if exist "%SAFE_SIGN_DIR%\owner-pub.pem" (
  if exist "%SAFE_SIGN_DIR%\owner-attestation.json" (
    if exist "%SAFE_SIGN_DIR%\owner-attestation.sig" (
      if exist "%SAFE_SIGN_DIR%\blind-manifest.json" (
        set "EXTRA_ARGS=--owner-pubkey ^"%SAFE_SIGN_DIR%\owner-pub.pem^" --owner-attestation ^"%SAFE_SIGN_DIR%\owner-attestation.json^" --owner-signature ^"%SAFE_SIGN_DIR%\owner-attestation.sig^" --require-owner-signature --blind-manifest-path ^"%SAFE_SIGN_DIR%\blind-manifest.json^""
      )
    )
  )
)

echo ============================================================================
echo   KHATTRI SOVEREIGN CORE v11.27 - LIVE 24/7 MONITOR + DEFENSE
echo   Dashboard: http://127.0.0.1:8090/    API: /inspector  /defense  /sovereign  /livez
echo   PUBLISH LOCKED. Self-defense ARMED. Zero network calls.
echo   Kill Switch: create STOP file inside app\  or press Ctrl+C
echo ============================================================================

rem --- keep-awake runs beside the worker so Windows cannot suspend it ---
start "KHATTRI-KEEP-AWAKE" /min python -I -B "%KIT_DIR%keep_awake.py" --interval 60

rem --- fail loudly, not by vanishing, if this PC has no usable python ---
python --version >nul 2>&1
if errorlevel 1 (
  echo [KHATTRI-ERROR] Python not found on PATH. Install Python 3.11+ and tick "Add to PATH".
  echo [KHATTRI-ERROR] Nothing was started. This window stays open so you can read this.
  pause
  goto :EOF
)

rem --- v11.21 smart preflight: same-version healthy = refuse; older/stale = auto-replace ---
python -I -B "%APP_DIR%\scripts\boot_preflight.py" --kit-root "%KIT_DIR%." --runtime "%RUNTIME_DIR%" --port 8090 > "%RUNTIME_DIR%\preflight.log" 2>&1
set "PREFLIGHT_RC=%ERRORLEVEL%"
type "%RUNTIME_DIR%\preflight.log"
if "%PREFLIGHT_RC%"=="2" (
  echo [KHATTRI-BOOT] Already LIVE - same-version worker healthy on :8090. Second window refused.
  echo [KHATTRI-BOOT] Use the first window. Nothing was started here.
  pause
  goto :EOF
)
if not "%PREFLIGHT_RC%"=="0" (
  echo [KHATTRI-BOOT] Preflight refused the launch (rc=%PREFLIGHT_RC%). See preflight.log above. Nothing was started here.
  pause
  exit /b 1
)

rem --- start the Drive telemetry mirror beside the worker (auto-detects the sync folder) ---
rem --- declare this kit version and flag a stale kit before any work starts ---
python -I -B "%APP_DIR%\scripts\kit_version.py" --kit-root "%KIT_DIR%." > "%RUNTIME_DIR%\kit-version-check.log" 2>&1
set "KIT_VER_RC=%ERRORLEVEL%"
type "%RUNTIME_DIR%\kit-version-check.log"
if "%KIT_VER_RC%" NEQ "0" (
  echo [KHATTRI-BOOT] Kit version check failed (rc=%KIT_VER_RC%). Continuing anyway.
)

rem --- L1 integrity guard: prove every pinned hash at boot, heal from a ---
rem --- verified snapshot when possible, else SECURITY-HALT.flag for a human ---
python -I -B "%APP_DIR%\scripts\integrity_guard.py" --once --kit-root "%KIT_DIR%." --runtime "%RUNTIME_DIR%" > "%RUNTIME_DIR%\integrity-boot.log" 2>&1
set "INTEGRITY_RC=%ERRORLEVEL%"
type "%RUNTIME_DIR%\integrity-boot.log"
if "%INTEGRITY_RC%"=="2" (
  echo [KHATTRI-BOOT] Integrity guard halted the kit. See integrity-boot.log above.
  pause
  goto :EOF
)
if exist "%RUNTIME_DIR%\SECURITY-HALT.flag" (
  echo [KHATTRI-BOOT] *** SECURITY HALT *** integrity guard refused this kit.
  echo [KHATTRI-BOOT] A human must look first. Nothing else was started.
  type "%RUNTIME_DIR%\SECURITY-HALT.flag"
  pause
  goto :EOF
)

rem --- start the Drive telemetry mirror beside the worker (auto-detects the sync folder) ---
start "KHATTRI-DRIVE-MIRROR" /min python -I -B "%APP_DIR%\scripts\laptop_runtime_mirror.py" --watch --interval 60 --source-dir "%RUNTIME_DIR%"

rem --- one-glance nightly summary, refreshed every pass so Drive always shows it ---
start "KHATTRI-NIGHTLY-STATUS" /min python -I -B "%APP_DIR%\scripts\nightly_status.py" --watch --interval 60 --kit-root "%KIT_DIR%." --runtime "%RUNTIME_DIR%"

rem --- bridge auto-updater: watches the synced Drive kit folder for a newer kit zip,
rem --- verifies VERSION + 100% SHA-256, swaps atomically, rolls back on failure ---
start "KHATTRI-AUTO-UPDATER" /min python -I -B "%APP_DIR%\scripts\auto_updater.py" --watch --interval 10 --kit-root "%KIT_DIR%." --runtime "%RUNTIME_DIR%"
rem --- v11.42: independent continuous supervisor (alias, tasks, sidecar proofs) ---
start "KHATTRI-CORE-SUPERVISOR" /min python -I -B "%APP_DIR%\scripts\core_supervisor.py" --watch --interval 60 --kit-root "%KIT_DIR%." --runtime "%RUNTIME_DIR%"

rem --- sovereign scheduler: runs the periodic guard jobs (integrity +
rem --- thermal + suite + backup rehearsal) so every layer stays live ---
start "KHATTRI-SCHEDULER" /min python -I -B "%APP_DIR%\scripts\sovereign_scheduler.py" --watch --kit-root "%KIT_DIR%." --runtime "%RUNTIME_DIR%"

set "OPEN_FLAG=--open-browser"
rem backoff starts at 5s and doubles to a 30s cap; a genuine security halt
rem or a real STOP/PAUSE.flag still exits immediately below.
set "BACKOFF=5"
set "ATTEMPT=1"
set "RB_ATTEMPT=0"
:WATCHDOG_LOOP
python -I -B "%APP_DIR%\deployment\ch1_ch2_worker\worker.py" ^
  --root "%APP_DIR%" ^
  --interval 60 ^
  --summary-only ^
  --vip-escort ^
  --health-host 0.0.0.0 ^
  --health-port 8090 ^
  --ledger-path "%LEDGER_FILE%" ^
  --clean-dir "%SCRATCH_DIR%" ^
  --heartbeat-path "%HB_FILE%" ^
  --live-dir "%RUNTIME_DIR%" ^
  %OPEN_FLAG% ^
  %EXTRA_ARGS%
set "RC=%ERRORLEVEL%"
set "OPEN_FLAG="
if "%RC%"=="2" (
  rem The worker returns 2 for a real STOP/PAUSE kill-switch AND for Ctrl+C or a
  closed console (same internal stop flag). A GENUINE SECURITY HALT (ledger tamper
  or an unauthorised dead-man env hook) leaves runtime\SECURITY-HALT.flag behind,
  which halts this watchdog for a human. Anything else is an interrupted window.
  if exist "%APP_DIR%\STOP" (
    echo [KHATTRI-WATCHDOG] Real kill-switch: STOP file present. Stopping safely.
    goto :EOF
  )
  if exist "%APP_DIR%\PAUSE.flag" (
    echo [KHATTRI-WATCHDOG] Real kill-switch: PAUSE.flag present. Stopping safely.
    goto :EOF
  )
  if exist "%RUNTIME_DIR%\SECURITY-HALT.flag" (
    echo [KHATTRI-WATCHDOG] *** SECURITY HALT *** runtime\SECURITY-HALT.flag is present.
    echo [KHATTRI-WATCHDOG] Ledger tamper or an unauthorised dead-man env hook was detected.
    echo [KHATTRI-WATCHDOG] The watchdog will NOT restart the worker. A human must look first.
    echo [KHATTRI-WATCHDOG] After investigation, delete runtime\SECURITY-HALT.flag and start again.
    echo [%DATE% %TIME%] security_halt rc=2 attempt=%ATTEMPT% >> "%RUNTIME_DIR%\watchdog-errors.log"
    type "%RUNTIME_DIR%\SECURITY-HALT.flag"
    pause
    goto :EOF
  )
  if exist "%RUNTIME_DIR%\ROLLBACK-REQUESTED.flag" (
    set /a RB_ATTEMPT+=1
    if !RB_ATTEMPT! GTR 2 (
      echo [KHATTRI-WATCHDOG] *** ROLLBACK FAILED TWICE *** A human must look first.
      echo [%DATE% %TIME%] rollback_failed_twice attempt=%ATTEMPT% >> "%RUNTIME_DIR%\watchdog-errors.log"
      pause
      goto :EOF
    )
    echo [KHATTRI-WATCHDOG] Boot probe failed on new code - rolling back (try !RB_ATTEMPT! of 2)...
    python -I -B "%APP_DIR%\scripts\auto_updater.py" --rollback --kit-root "%KIT_DIR%." --runtime "%RUNTIME_DIR%"
    timeout /t 5 /nobreak >nul
    goto :WATCHDOG_LOOP
  )
  echo [KHATTRI-WATCHDOG] Worker stopped (exit 2) with no STOP/PAUSE/SECURITY-HALT flag - interrupted window.
  echo [KHATTRI-WATCHDOG] Auto-Heal restarting in 5 seconds...
  timeout /t 5 /nobreak >nul
  goto :WATCHDOG_LOOP
)

rem --- never vanish: log every unexpected exit and keep the window readable ---
rem --- transient glitch: log it, back off progressively, then retry ---
set /a BACKOFF=%BACKOFF%*2
if !BACKOFF! GTR 30 set BACKOFF=30
echo [KHATTRI-WATCHDOG] Worker exited with code %RC%. Auto-Heal retry in !BACKOFF!s (attempt %ATTEMPT%)...
echo [%DATE% %TIME%] worker_exit rc=%RC% attempt=%ATTEMPT% backoff=!BACKOFF! >> "%RUNTIME_DIR%\watchdog-errors.log"
timeout /t !BACKOFF! /nobreak >nul
set /a ATTEMPT+=1
goto :WATCHDOG_LOOP
