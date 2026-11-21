@echo off
chcp 65001 >nul
schtasks /Delete /TN "KhattriSovereignCoreV11" /F
schtasks /Delete /TN "KhattriSovereignCoreV11-KeepAlive" /F
echo [OK] KhattriSovereignCoreV11 auto-start + keep-alive removed cleanly.
pause
