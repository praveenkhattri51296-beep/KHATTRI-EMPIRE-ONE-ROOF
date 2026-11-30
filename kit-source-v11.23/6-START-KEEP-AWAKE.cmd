@echo off
setlocal DisableDelayedExpansion
echo V1 Keep-Awake belongs to the existing runner. This shortcut is status-only.
python -I -B "%~dp0app\scripts\core_supervisor.py" --once
exit /b %ERRORLEVEL%
