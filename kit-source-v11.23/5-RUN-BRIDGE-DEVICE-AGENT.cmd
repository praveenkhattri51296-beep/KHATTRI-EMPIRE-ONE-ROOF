@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================================
echo   KHATTRI BRIDGE DEVICE AGENT v11.24 - OUTBOUND ONLY, READ-ONLY INVENTORY
echo   Reads NAMES and SIZES only. Never opens vaults. Never connects to internet.
echo   trading / finance / vault / credentials / token files are excluded by name.
echo   Legal-uploader zip (Khattri-YouTube-Legal-Uploader-v1.zip) is in scope
echo   for inventory listing only — upload to Drive BY HAND from KHATTRI-BLIND-OUTPUT.
echo ============================================================================
echo.
echo [1/2] Metadata only (names + sizes + timestamps)
python -I -B bridge_device_agent.py
echo.
echo [2/2] Same inventory WITH SHA-256 of allowed files (slower, still no secrets)
python -I -B bridge_device_agent.py --hash
echo.
echo Manifest written to KHATTRI-BLIND-OUTPUT\SAFE-UPLOAD-TO-DRIVE\
echo Upload that ONE json to Drive BY HAND. The agent never connects itself.
pause
