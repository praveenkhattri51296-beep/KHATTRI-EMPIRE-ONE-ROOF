@echo off
setlocal DisableDelayedExpansion
rem Explicit existing-task registration; no task or process is started here.
python -I -B "%~dp0app\scripts\core_supervisor.py" --autostart-only
exit /b %ERRORLEVEL%
