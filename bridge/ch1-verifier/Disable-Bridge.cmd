@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Get-ScheduledTask -TaskName 'UnfortunatelyHumanReadOnlyVerifier' -ErrorAction SilentlyContinue | Disable-ScheduledTask"
echo Read-only verifier task disabled. Encrypted local authorization was retained for recovery.
pause
