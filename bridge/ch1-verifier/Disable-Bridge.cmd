@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Get-ScheduledTask -TaskName 'UnfortunatelyHumanReadOnlyVerifierV9','UnfortunatelyHumanReadOnlyVerifierV8','UnfortunatelyHumanReadOnlyVerifierV7','UnfortunatelyHumanReadOnlyVerifierV6','UnfortunatelyHumanReadOnlyVerifierV5','UnfortunatelyHumanReadOnlyVerifier' -ErrorAction SilentlyContinue | Disable-ScheduledTask"
echo Read-only verifier tasks disabled. Encrypted local authorization was retained for recovery.
pause
