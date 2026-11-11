@echo off
setlocal EnableExtensions DisableDelayedExpansion
title PERSONAL ENCRYPTED VAULT - OWNER ONLY
color 0B
cd /d "%~dp0"

echo ==============================================================
echo   PERSONAL ENCRYPTED VAULT - OWNER ONLY
echo   Password is entered invisibly and never uploaded or logged.
echo ==============================================================
echo.
where node.exe >nul 2>nul
if errorlevel 1 (
  color 0C
  echo ERROR: Node.js is not installed or is not available in PATH.
  echo Install the official Node.js LTS, then run START-HERE.cmd again.
  echo.
  pause
  exit /b 2
)

:menu
echo.
echo [1] CREATE encrypted backup from a file or folder
echo [2] VERIFY every file in an encrypted backup
echo [3] RESTORE into a new folder
echo [4] INSPECT format without unlocking
echo [5] EXIT
echo.
choice /C 12345 /N /M "Choose 1-5: "
if errorlevel 5 exit /b 0
if errorlevel 4 goto inspect
if errorlevel 3 goto restore
if errorlevel 2 goto verify
if errorlevel 1 goto create

:create
set "SOURCE="
set "OUTPUT="
echo.
set /p "SOURCE=Drag a personal file/folder here, or type its full path: "
set "SOURCE=%SOURCE:"=%"
if not defined SOURCE goto menu
set /p "OUTPUT=Output .pvault path [Desktop\Personal-Backup.pvault]: "
set "OUTPUT=%OUTPUT:"=%"
if not defined OUTPUT set "OUTPUT=%USERPROFILE%\Desktop\Personal-Backup.pvault"
echo.
echo Your passphrase will NOT appear while typing. Use a NEW passphrase.
node.exe "%~dp0vault.js" create --source "%SOURCE%" --output "%OUTPUT%"
if errorlevel 1 color 0C
if not errorlevel 1 color 0A
echo.
pause
color 0B
goto menu

:verify
set "VAULT="
echo.
set /p "VAULT=Drag the .pvault file here, or type its full path: "
set "VAULT=%VAULT:"=%"
if not defined VAULT goto menu
node.exe "%~dp0vault.js" verify --vault "%VAULT%"
if errorlevel 1 color 0C
if not errorlevel 1 color 0A
echo.
pause
color 0B
goto menu

:restore
set "VAULT="
set "DEST="
echo.
set /p "VAULT=Drag the .pvault file here, or type its full path: "
set "VAULT=%VAULT:"=%"
if not defined VAULT goto menu
set /p "DEST=NEW empty destination path [Desktop\Personal-Restored]: "
set "DEST=%DEST:"=%"
if not defined DEST set "DEST=%USERPROFILE%\Desktop\Personal-Restored"
node.exe "%~dp0vault.js" extract --vault "%VAULT%" --destination "%DEST%"
if errorlevel 1 color 0C
if not errorlevel 1 color 0A
echo.
pause
color 0B
goto menu

:inspect
set "VAULT="
echo.
set /p "VAULT=Drag the .pvault file here, or type its full path: "
set "VAULT=%VAULT:"=%"
if not defined VAULT goto menu
node.exe "%~dp0vault.js" inspect --vault "%VAULT%"
echo.
pause
goto menu
