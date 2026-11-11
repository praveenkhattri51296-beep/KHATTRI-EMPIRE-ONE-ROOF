@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0remove.ps1"
if errorlevel 1 echo Removal encountered an error. Check Task Scheduler and %%LOCALAPPDATA%%\UnfortunatelyHumanVerifier.
pause
