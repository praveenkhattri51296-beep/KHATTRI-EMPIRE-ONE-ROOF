@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul && (py -3 verifier.py --preflight & exit /b %errorlevel%)
where python >nul 2>nul && (python verifier.py --preflight & exit /b %errorlevel%)
echo BLOCKED=Python 3 not found. Nothing was installed or changed.
exit /b 1
