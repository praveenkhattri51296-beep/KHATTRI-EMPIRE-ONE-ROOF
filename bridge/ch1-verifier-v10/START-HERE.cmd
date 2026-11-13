@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0verifier.py" (
  echo BLOCKED=Package is incomplete. Extract the entire ZIP before running this launcher.
  goto blocked
)
where py >nul 2>nul
if not errorlevel 1 goto use_py
where python >nul 2>nul
if not errorlevel 1 goto use_python
echo BLOCKED=Python 3.11 or newer was not found. Nothing was installed or changed.
goto blocked

:use_py
py -3 verifier.py --preflight
set "result=%errorlevel%"
goto finished

:use_python
python verifier.py --preflight
set "result=%errorlevel%"
goto finished

:finished
echo.
if "%result%"=="0" (
  echo READY=Offline safety diagnostic passed. Next, double-click APPROVE-READONLY.cmd.
) else (
  echo BLOCKED=Offline safety diagnostic failed. Read the message above; no OAuth or channel change was made.
)
echo Press any key to close this diagnostic window.
pause >nul
exit /b %result%

:blocked
echo.
echo Press any key to close this diagnostic window.
pause >nul
exit /b 1
