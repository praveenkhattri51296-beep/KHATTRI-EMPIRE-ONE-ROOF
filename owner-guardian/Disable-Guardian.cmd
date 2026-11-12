@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Disable-ScheduledTask -TaskName 'OwnerSecurityGuardianV2' -ErrorAction SilentlyContinue | Out-Null"
echo Owner Guardian automation disabled. Reports were retained.
pause
