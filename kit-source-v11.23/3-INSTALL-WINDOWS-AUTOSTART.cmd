@echo off
chcp 65001 >nul
setlocal
set "TARGET=D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11\1-START-LIVE-24X7-CORE-V11.cmd"
set "KEEPALIVE=D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11\10-KEEPALIVE.cmd"
echo Installing standard user-level Windows Logon Auto-Start (No Admin needed)...
schtasks /Create /TN "KhattriSovereignCoreV11" /TR ""%TARGET%"" /SC ONLOGON /RL LIMITED /F
if %ERRORLEVEL%==0 (
  echo [OK] KhattriSovereignCoreV11 auto-start installed for your Windows login!
) else (
  echo [ERROR] Could not register logon task. You can still run 1-START-LIVE-24X7-CORE-V11.cmd directly.
)
echo Installing 5-minute keep-alive: relaunches 1-START only if the worker is absent.
echo It never kills anything and never launches through STOP/PAUSE/SECURITY-HALT.
schtasks /Create /TN "KhattriSovereignCoreV11-KeepAlive" /TR ""%KEEPALIVE%"" /SC MINUTE /MO 5 /RL LIMITED /F
if %ERRORLEVEL%==0 (
  echo [OK] KhattriSovereignCoreV11-KeepAlive installed: the loop self-heals even if a window is closed.
) else (
  echo [ERROR] Could not register keep-alive task. Re-run this file once.
)
pause
