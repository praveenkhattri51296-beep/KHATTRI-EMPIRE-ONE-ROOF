@echo off
setlocal
cd /d "%~dp0"
echo This opens a local file chooser, then the official Google read-only consent page.
echo No PowerShell, installation, Administrator mode, token persistence, or channel write is used.
where py >nul 2>nul && (py -3 verifier.py --guided & exit /b %errorlevel%)
where python >nul 2>nul && (python verifier.py --guided & exit /b %errorlevel%)
echo BLOCKED=Python 3 not found. Nothing was installed or changed.
exit /b 1
