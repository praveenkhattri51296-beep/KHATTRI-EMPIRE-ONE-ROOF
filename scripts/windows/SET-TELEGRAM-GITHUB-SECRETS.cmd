@echo off
setlocal EnableExtensions
rem One-time helper: push your Telegram bot token + chat id into THIS repo's
rem GitHub Secrets/Variables, straight from your own laptop, using YOUR OWN
rem GitHub login.
rem
rem Why this has to run on your laptop and not from the cloud agent: GitHub
rem deliberately refuses to let an automation/integration token read or write
rem repository secrets (confirmed by actually trying it -- GitHub replied
rem "403 Resource not accessible by integration"). Only a real logged-in
rem GitHub account with admin/write access to the repo can do this, which is
rem exactly what "gh auth login" below gives you, once, from here.
rem
rem What this needs, once:
rem   1. GitHub CLI ("gh") installed -- https://cli.github.com/
rem      (or run: winget install --id GitHub.cli -e)
rem   2. You logged into YOUR OWN GitHub account (this script starts that
rem      for you via your browser if you are not logged in yet)
rem
rem What this does NOT do: it does not save your token/chat-id to any file
rem on this machine. It reads them from you right now, in this window only,
rem and sends them straight to GitHub's own encrypted secret store -- not
rem even GitHub's own UI can show a secret's value back to you afterwards.

set "REPO=praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF"

where gh >nul 2>nul
if errorlevel 1 (
    echo BLOCKED: GitHub CLI ^(gh^) was not found on this machine.
    echo Install it first: https://cli.github.com/
    echo ^(or run: winget install --id GitHub.cli -e^)
    echo Then double-click this file again. Nothing was changed.
    pause
    exit /b 1
)

echo === 1/4: Checking your GitHub login ===
gh auth status >nul 2>nul
if errorlevel 1 (
    echo Not logged in yet -- opening GitHub login in your browser...
    gh auth login --hostname github.com --git-protocol https --web
    if errorlevel 1 (
        echo BLOCKED: GitHub login did not complete. Try again.
        pause
        exit /b 1
    )
) else (
    echo Already logged in.
)

echo.
echo === 2/4: Telegram bot token ===
echo Paste the token BotFather gave you (looks like 123456789:AAFfake...)
echo (it will be visible as you type/paste here -- that is normal for this
echo  console window; nothing is written to disk)
set /p TG_TOKEN="Token: "
if "%TG_TOKEN%"=="" (
    echo BLOCKED: no token entered. Nothing was changed.
    pause
    exit /b 1
)

echo.
echo === 3/4: Telegram chat id ===
echo Paste the numeric chat id from the getUpdates URL step.
set /p TG_CHATID="Chat ID: "
if "%TG_CHATID%"=="" (
    echo BLOCKED: no chat id entered. Nothing was changed.
    pause
    exit /b 1
)

echo.
echo === 4/4: Sending to GitHub (repo: %REPO%) ===
gh secret set TELEGRAM_BOT_TOKEN --repo "%REPO%" --body "%TG_TOKEN%"
if errorlevel 1 goto failed
echo   TELEGRAM_BOT_TOKEN set.

gh secret set TELEGRAM_CHAT_ID --repo "%REPO%" --body "%TG_CHATID%"
if errorlevel 1 goto failed
echo   TELEGRAM_CHAT_ID set.

rem Repo "variables" need gh >= 2.30 for the "gh variable" subcommand, but
rem the raw REST API works on any gh version, so use that directly -- try
rem creating it, and if it already exists, update it instead.
gh api --method POST -H "Accept: application/vnd.github+json" "/repos/%REPO%/actions/variables" -f name="CHANNEL_READINESS_NOTIFY_ENABLED" -f value="true" >nul 2>nul
if errorlevel 1 (
    gh api --method PATCH -H "Accept: application/vnd.github+json" "/repos/%REPO%/actions/variables/CHANNEL_READINESS_NOTIFY_ENABLED" -f value="true" >nul 2>nul
    if errorlevel 1 goto failed
)
echo   CHANNEL_READINESS_NOTIFY_ENABLED=true set.

echo.
echo DONE. Both secrets and the enable switch are live on GitHub now.
echo The automatic every-15-minutes message will start on its own.
echo.
echo Want to test it RIGHT NOW instead of waiting? Run this one line:
echo   gh workflow run channel-readiness-notify.yml --repo %REPO%
echo Then check your Telegram in under a minute.
pause
exit /b 0

:failed
echo.
echo BLOCKED: GitHub rejected the request above. Common causes:
echo   - You are logged into a GitHub account that is NOT an admin/owner
echo     of this repo (secrets need write/admin access on the repo).
echo   - No internet connection right now.
echo Fix the cause above and double-click this file again.
pause
exit /b 1
