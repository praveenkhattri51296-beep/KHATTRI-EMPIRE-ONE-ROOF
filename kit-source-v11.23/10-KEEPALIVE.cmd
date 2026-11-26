@echo off
setlocal DisableDelayedExpansion
rem Existing five-minute task. Same foreground owner, no heartbeat takeover.
python -I -B "%~dp0app\scripts\core_supervisor.py" --watch
exit /b %ERRORLEVEL%
