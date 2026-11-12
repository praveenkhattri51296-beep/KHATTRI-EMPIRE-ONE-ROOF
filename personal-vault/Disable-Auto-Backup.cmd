@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Get-ScheduledTask -TaskName 'OwnerSecureVaultV2Backup' -ErrorAction SilentlyContinue | Disable-ScheduledTask"
echo Weekly encrypted vault snapshots disabled. Existing encrypted backups were retained.
pause
