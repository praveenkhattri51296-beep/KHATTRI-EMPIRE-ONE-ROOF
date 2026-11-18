@echo off
:: ================================================================
:: CH2-Laptop-Sync Bridge — Windows Laptop Startup
:: Owner: Parveen Khattri (Exclusive Loyalty)
:: Security: Private only. Publish locked.
:: ================================================================
echo.
echo ================================================================
echo   KHATTRI SOVEREIGN CORE v11 — CH2 LAPTOP BRIDGE
echo   Owner: Parveen-Puri-Khattri-Owner
echo ================================================================
echo.

:: 1. Verify kit exists
if not exist "Khattri-Sovereign-Core-v11-Laptop-Kit.zip" (
    echo [ERROR] Kit ZIP not found in this folder.
    echo   Download from Drive: 00-KHATTRI-LAPTOP-24X7-CORE-V11
    echo   File ID: 1X952KgV2ZT8PTT92eJvLkiynUa_AcdW0
    pause
    exit /b 1
)

echo [OK] Kit ZIP found.

:: 2. Verify SHA-256
echo [INFO] Verifying SHA-256...
powershell -Command "Get-FileHash 'Khattri-Sovereign-Core-v11-Laptop-Kit.zip' -Algorithm SHA256 | Format-List Hash"

:: 3. Extract kit
if not exist "Khattri-Sovereign-Core-v11" (
    echo [INFO] Extracting kit...
    powershell -Command "Expand-Archive -Path 'Khattri-Sovereign-Core-v11-Laptop-Kit.zip' -DestinationPath 'Khattri-Sovereign-Core-v11'"
)

:: 4. Run version check
if exist "Khattri-Sovereign-Core-v11\laptop_version_check.py" (
    echo [INFO] Running laptop version check...
    python "Khattri-Sovereign-Core-v11\laptop_version_check.py"
)

:: 5. Check cloud backend :8090
echo [INFO] Checking cloud backend :8090...
powershell -Command "try { Invoke-RestMethod -Uri 'http://127.0.0.1:8090/livez' -TimeoutSec 5 } catch { echo [WARN] Cloud backend :8090 not reachable. Start it or deploy to VPS. }"

:: 6. Voice cast lock reminder
echo.
echo ================================================================
echo   VOICE CAST LOCK (tb-s01e01):
echo     GOLU:    voice-46
echo     KHATTRI: voice-54
echo     ROCKY:   voice-55
echo     PROFESSOR: voice-59 (audition pending)
echo ================================================================
echo   PUBLISH: LOCKED (publish_authorized = false)
echo   PRIVATE: YES
echo ================================================================
echo.
pause
