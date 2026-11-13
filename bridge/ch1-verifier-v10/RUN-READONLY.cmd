@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
  echo Usage: RUN-READONLY.cmd "C:\path\to\installed-app-client.json"
  echo No credential file is bundled, copied, printed, or uploaded.
  exit /b 2
)
where py >nul 2>nul && (py -3 verifier.py --client-config "%~1" --output "%USERPROFILE%\Downloads\ch1-owner-control-receipt.json" & exit /b %errorlevel%)
where python >nul 2>nul && (python verifier.py --client-config "%~1" --output "%USERPROFILE%\Downloads\ch1-owner-control-receipt.json" & exit /b %errorlevel%)
echo BLOCKED=Python 3 not found. Nothing was installed or changed.
exit /b 1
