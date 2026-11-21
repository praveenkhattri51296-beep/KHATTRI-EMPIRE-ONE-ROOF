@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================================
echo   KHATTRI KEEP-AWAKE v11.1 - stops Windows sleeping while plugged in
echo   Keep this window open. Closing it releases the hold.
echo   NOTE: this PREVENTS sleep. It cannot wake a laptop that already slept.
echo ============================================================================
python -I -B keep_awake.py --interval 60
pause
