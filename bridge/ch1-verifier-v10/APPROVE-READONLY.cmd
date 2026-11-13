@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0verifier.py" (
  echo BLOCKED=Package is incomplete. Extract the entire ZIP before running this launcher.
  echo Press any key to close this window.
  pause >nul
  exit /b 1
)
echo This opens a local file chooser, then the official Google read-only consent page.
echo No PowerShell, installation, Administrator mode, token persistence, or channel write is used.
where py >nul 2>nul
if not errorlevel 1 goto use_py
where python >nul 2>nul
if not errorlevel 1 goto use_python
echo BLOCKED=Python 3.11 or newer was not found. Nothing was installed or changed.
echo Press any key to close this window.
pause >nul
exit /b 1

:use_py
py -3 verifier.py --guided
set "result=%errorlevel%"
if "%result%"=="0" start "" explorer.exe /select,"%USERPROFILE%\Downloads\ch1-owner-control-receipt.json"
exit /b %result%

:use_python
python verifier.py --guided
set "result=%errorlevel%"
if "%result%"=="0" start "" explorer.exe /select,"%USERPROFILE%\Downloads\ch1-owner-control-receipt.json"
exit /b %result%
