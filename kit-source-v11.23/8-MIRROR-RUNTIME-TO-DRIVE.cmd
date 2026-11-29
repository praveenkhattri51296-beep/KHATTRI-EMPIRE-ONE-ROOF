@echo off
setlocal DisableDelayedExpansion
rem Read-only preview. Existing reviewed binding and owned mirror are unchanged.
python -I -B "%~dp0app\scripts\laptop_runtime_mirror.py" --detect-only
exit /b %ERRORLEVEL%
