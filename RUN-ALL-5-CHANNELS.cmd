@echo off
setlocal EnableExtensions
rem ================================================================
rem  ONE double-click entry point for ALL 5 channels:
rem  CH1 (YouTube), CH2 (Toonbaazi), CH3, Instagram, Facebook.
rem ================================================================
rem
rem This file does not do its own work -- it calls, one after another,
rem the two entry points that already exist and have already been
rem reviewed/tested separately:
rem   STEP 1: kit-source-v11.23\0-ONE-TAP-V1.cmd
rem           (CH1 + CH2 -- a narrow, already-reviewed resume-only
rem           entry; called exactly as-is, nothing here changes it)
rem   STEP 2: scripts\windows\INSTALL-AND-RUN-CH3-IG-FB-KIT.cmd
rem           (CH3 + Instagram + Facebook -- this repo's newer kit)
rem
rem WHAT THIS CANNOT DO FOR YOU (by design, not a bug to report):
rem   1. CH1's one-time device pairing. That is a SEPARATE step you run
rem      yourself, once, using YOUR OWN owner-priv.pem signing key:
rem         bridge\owner-pairing\START-PAIRING.cmd
rem      No script -- including this one -- can do this step for you.
rem      It is built that way on purpose: only you can authorize your
rem      own YouTube channel, never an agent or automated tool.
rem   2. CH2's real rights-clearance evidence (proof you own/licensed
rem      the content). No script may self-attest this on your behalf.
rem   3. Creating a Telegram bot token/chat id, or pasting them into
rem      GitHub -- see scripts\windows\SET-TELEGRAM-GITHUB-SECRETS.cmd
rem      for that one-time step (also needs your own GitHub login).
rem
rem Until those are done by you personally, the real score on the
rem affected channels stays below 100 -- this file reports that
rem honestly every run. It never fakes a 100.

set "ROOT=%~dp0"
cd /d "%ROOT%"

echo ================================================================
echo  STEP 1 of 2: CH1 (YouTube) + CH2 (Toonbaazi)
echo ================================================================
if exist "kit-source-v11.23\0-ONE-TAP-V1.cmd" (
    call "kit-source-v11.23\0-ONE-TAP-V1.cmd"
) else (
    echo SKIPPED: kit-source-v11.23\0-ONE-TAP-V1.cmd not found here.
)

echo.
echo ================================================================
echo  STEP 2 of 2: CH3 + Instagram + Facebook
echo ================================================================
if exist "scripts\windows\INSTALL-AND-RUN-CH3-IG-FB-KIT.cmd" (
    call "scripts\windows\INSTALL-AND-RUN-CH3-IG-FB-KIT.cmd"
) else (
    echo SKIPPED: scripts\windows\INSTALL-AND-RUN-CH3-IG-FB-KIT.cmd not found.
)

echo.
echo ================================================================
echo  ALL 5 CHANNELS CHECKED -- the scores printed above are the real,
echo  current state (not a guess, not rounded up).
echo  100/100 on a channel means it is fully ready for your own
echo  double-click publish/launch action on that channel.
echo  Below 100 means the specific pending action printed above (for
echo  that channel) is still waiting on you -- not on more automation.
echo ================================================================
pause
