@echo off
setlocal EnableExtensions
rem ================================================================
rem  START HERE -- the one file to double-click for everything.
rem ================================================================
rem This does not invent new logic -- it just asks you 2 short
rem questions, then runs the already-built, already-tested pieces for
rem you in the right order:
rem   - scripts\windows\SET-TELEGRAM-GITHUB-SECRETS.cmd (only if you
rem     say yes AND you have not already done it)
rem   - RUN-ALL-5-CHANNELS.cmd (always, at the end)
rem
rem What this still CANNOT do for you, by design (not a limitation of
rem this file -- see RUN-ALL-5-CHANNELS.cmd for the full why):
rem   - CH1's one-time device pairing (needs your own private key)
rem   - CH2's real rights-clearance evidence (a legal proof only you
rem     can supply)
rem Both keep showing up as "pending" below 100 until you personally
rem do them. No setup, here or anywhere, changes that.

set "ROOT=%~dp0"
cd /d "%ROOT%"

echo ================================================================
echo  START HERE
echo ================================================================
echo.
echo This will check/run everything that CAN be automated for all 5
echo channels (CH1, CH2, CH3, Instagram, Facebook).
echo.

echo --- Telegram score notifications ---
if exist ".env" (
    echo .env already exists here -- skipping the Telegram setup question.
    echo (If you still need to push TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID to
    echo  GitHub, run scripts\windows\SET-TELEGRAM-GITHUB-SECRETS.cmd by
    echo  itself any time.)
) else (
    echo No .env found yet in this folder.
    set /p DO_TELEGRAM="Set up Telegram score notifications now? (y/n): "
    if /I "%DO_TELEGRAM%"=="y" (
        if exist "scripts\windows\SET-TELEGRAM-GITHUB-SECRETS.cmd" (
            call "scripts\windows\SET-TELEGRAM-GITHUB-SECRETS.cmd"
        ) else (
            echo SKIPPED: scripts\windows\SET-TELEGRAM-GITHUB-SECRETS.cmd not found.
        )
    ) else (
        echo Skipping for now -- you can run
        echo scripts\windows\SET-TELEGRAM-GITHUB-SECRETS.cmd any time later.
    )
)

echo.
echo --- All 5 channels: install, test-gate, real score ---
if exist "RUN-ALL-5-CHANNELS.cmd" (
    call "RUN-ALL-5-CHANNELS.cmd"
) else (
    echo SKIPPED: RUN-ALL-5-CHANNELS.cmd not found here.
    pause
)

exit /b 0
