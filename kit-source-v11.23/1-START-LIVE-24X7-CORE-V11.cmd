@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "NoDefaultCurrentDirectoryInExePath=1"
rem V1 launcher. The existing supervisor acquires ownership before side effects.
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
echo V1_LAUNCH_START entry=1-START-LIVE-24X7-CORE-V11.cmd
%V1_PY% -I -B "%~dp0app\scripts\core_supervisor.py" --watch
set "V1_RC=%ERRORLEVEL%"
echo V1_LAUNCH_EXIT code=%V1_RC%
exit /b %V1_RC%
