@echo off
chcp 65001 >nul
schtasks /Delete /TN "KhattriSovereignCoreV11" /F
echo [OK] KhattriSovereignCoreV11 auto-start removed cleanly.
pause
