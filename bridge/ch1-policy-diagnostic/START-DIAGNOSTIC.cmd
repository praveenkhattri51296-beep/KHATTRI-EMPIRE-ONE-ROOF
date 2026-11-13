@echo off
setlocal EnableExtensions
title Unfortunately Human - Policy Diagnostic V1

rem This diagnostic is intentionally CMD-only. It does not invoke PowerShell,
rem OAuth, network tools, installers, scheduled tasks, or channel APIs.
set "PS_PRESENT=NO"
set "MACHINE_PS_POLICY=NOT_SET_OR_NOT_VISIBLE"
set "USER_PS_POLICY=NOT_SET_OR_NOT_VISIBLE"
set "APPLOCKER_QUERY=NOT_AVAILABLE"
set "WDAC_POLICY=NOT_OBSERVED"

where powershell.exe >nul 2>nul && set "PS_PRESENT=YES"
reg query "HKLM\SOFTWARE\Policies\Microsoft\Windows\PowerShell" >nul 2>nul && set "MACHINE_PS_POLICY=SET_AND_VISIBLE"
reg query "HKCU\SOFTWARE\Policies\Microsoft\Windows\PowerShell" >nul 2>nul && set "USER_PS_POLICY=SET_AND_VISIBLE"
sc query AppIDSvc >nul 2>nul && set "APPLOCKER_QUERY=AVAILABLE"
if exist "%WINDIR%\System32\CodeIntegrity\SIPolicy.p7b" set "WDAC_POLICY=OBSERVED"

cls
echo ============================================================
echo  UNFORTUNATELY HUMAN - SAFE POLICY DIAGNOSTIC V1
echo ============================================================
echo CMD_DIAGNOSTIC_LAUNCHED=YES
echo POWERSHELL_PRESENT=%PS_PRESENT%
echo MACHINE_POWERSHELL_POLICY=%MACHINE_PS_POLICY%
echo USER_POWERSHELL_POLICY=%USER_PS_POLICY%
echo APPLOCKER_SERVICE_QUERY=%APPLOCKER_QUERY%
echo WDAC_POLICY_FILE=%WDAC_POLICY%
echo POWERSHELL_INVOKED=NO
echo EXECUTION_POLICY_BYPASS=NO
echo OAUTH_STARTED=NO
echo NETWORK_REQUESTS=NO
echo FILES_WRITTEN=NO
echo TASKS_CHANGED=NO
echo CHANNEL_WRITES=NO
echo ADMIN_REQUIRED=NO
echo ============================================================
echo.
echo This result does not prove why Windows blocked V9 and does not
echo verify the YouTube channel. It only proves this CMD-only diagnostic
echo launched and reports coarse, non-secret policy signals.
echo.
echo If comfortable, copy only the KEY=VALUE lines above to Arena.
echo Do not share usernames, paths, policy contents, tokens, or screenshots.
echo.
echo The unchanged Verifier V9 must NOT be retried.
pause >nul
endlocal
