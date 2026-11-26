@echo off
setlocal DisableDelayedExpansion
rem V1 launcher. The existing supervisor acquires ownership before side effects.
python -I -B "%~dp0app\scripts\core_supervisor.py" --watch
exit /b %ERRORLEVEL%
