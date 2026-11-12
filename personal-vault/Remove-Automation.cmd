@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$t='OwnerSecureVaultV2Backup'; Disable-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue; Unregister-ScheduledTask -TaskName $t -Confirm:$false -ErrorAction SilentlyContinue; $r=Join-Path $env:LOCALAPPDATA 'OwnerSecureVaultV2'; if(Test-Path -LiteralPath $r){Remove-Item -LiteralPath $r -Recurse -Force}; Write-Host 'Automation and DPAPI settings removed. Existing .pvault backups retained.'"
echo.
pause
