@echo off
chcp 65001 >nul
setlocal
set "TARGET=%~dp01-START-LIVE-24X7-CORE-V11.cmd"
echo Installing standard user-level Windows Logon Auto-Start (No Admin needed)...
schtasks /Create /TN "KhattriSovereignCoreV11" /TR ""%TARGET%"" /SC ONLOGON /RL LIMITED /F
if %ERRORLEVEL%==0 (
  echo [OK] KhattriSovereignCoreV11 auto-start installed for your Windows login!
) else (
  echo [ERROR] Could not register task. You can still run 1-START-LIVE-24X7-CORE-V11.cmd directly.
)
pause
