@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "NoDefaultCurrentDirectoryInExePath=1"
rem Approved installed kit only. Same existing Stage-1 prep, never legacy startup.
python -I -B "%~dp0app\scripts\laptop_runtime_mirror.py" --one-tap-resume
set "V1_RC=%ERRORLEVEL%"
if "%V1_RC%"=="9009" echo HOLD: Trusted Python not available. Nothing was started.
rem Explorer closes this window automatically. No key or second click required.
"%SystemRoot%\System32\timeout.exe" /T 15 /NOBREAK >nul 2>&1
exit /b %V1_RC%
