@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "NoDefaultCurrentDirectoryInExePath=1"
rem Approved installed kit only. Same existing Stage-1 prep, never legacy startup.
set "V1_PY="
py -3 -I -c "import sys;sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if not errorlevel 1 set "V1_PY=py -3"
if defined V1_PY goto v1_run
python -I -c "import sys;sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if not errorlevel 1 set "V1_PY=python"
if defined V1_PY goto v1_run
echo V1_LAUNCH_HOLD reason=python_3_10_required actions_started=false
exit /b 2
:v1_run
if /I "%~1"=="--proof-only" goto v1_proof
echo V1_LAUNCH_START entry=0-ONE-TAP-V1.cmd
%V1_PY% -I -B "%~dp0app\scripts\laptop_runtime_mirror.py" --one-tap-resume
set "V1_RC=%ERRORLEVEL%"
echo V1_LAUNCH_EXIT code=%V1_RC%
rem Explorer closes this window automatically. No key or second click required.
"%SystemRoot%\System32\timeout.exe" /T 15 /NOBREAK >nul 2>&1
exit /b %V1_RC%

:v1_proof
rem Explicit report-only branch: no resume, task install, update or loop start.
%V1_PY% -I -B "%~dp0app\scripts\system_manifest.py" --kit-root "%~dp0." --safe-prep-check
exit /b %ERRORLEVEL%
