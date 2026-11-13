@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0verifier.py" (
  echo BLOCKED=Package is incomplete. Extract the entire ZIP before running this launcher.
  exit /b 1
)
if "%~1"=="" (
  echo Usage: RUN-READONLY.cmd "C:\path\to\installed-app-client.json"
  echo No credential file is bundled, copied, printed, or uploaded.
  exit /b 2
)
where py >nul 2>nul
if not errorlevel 1 goto use_py
where python >nul 2>nul
if not errorlevel 1 goto use_python
echo BLOCKED=Python 3 not found. Nothing was installed or changed.
exit /b 1

:use_py
py -3 verifier.py --client-config "%~1" --output "%USERPROFILE%\Downloads\ch1-owner-control-receipt.json"
exit /b %errorlevel%

:use_python
python verifier.py --client-config "%~1" --output "%USERPROFILE%\Downloads\ch1-owner-control-receipt.json"
exit /b %errorlevel%
