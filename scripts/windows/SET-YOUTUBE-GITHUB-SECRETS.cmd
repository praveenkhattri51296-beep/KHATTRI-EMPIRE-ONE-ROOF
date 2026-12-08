@echo off
setlocal EnableExtensions
rem One-time helper: get your YouTube upload refresh token from Google AND
rem push it straight into THIS repo's GitHub Secrets, in one double-click,
rem straight from your own laptop, using YOUR OWN Google + GitHub logins.
rem
rem Why this has to run on your laptop and not from the cloud agent:
rem   1. Google's OAuth consent screen can only be approved by a real human
rem      signed into a real browser -- there is no API shortcut for this,
rem      by Google's own design.
rem   2. GitHub deliberately refuses to let an automation/integration token
rem      read or write repository secrets (confirmed by actually trying it
rem      -- GitHub replied "403 Resource not accessible by integration").
rem      Only a real logged-in GitHub account with admin/write access to
rem      the repo can do this, which is exactly what "gh auth login" below
rem      gives you, once, from here -- the same pattern already used by
rem      SET-TELEGRAM-GITHUB-SECRETS.cmd.
rem
rem What you need BEFORE running this, once only:
rem   1. Your own Google Cloud OAuth client id + secret (Google Cloud
rem      Console -> APIs & Services -> Credentials -> Create Credentials ->
rem      OAuth client ID -> Desktop app). Nothing here can create this for
rem      you -- it is a Google-mandated human action.
rem   2. Python 3 installed -- https://www.python.org/downloads/
rem   3. GitHub CLI ("gh") installed -- https://cli.github.com/
rem      (or run: winget install --id GitHub.cli -e)
rem
rem What this does NOT do: it does not save your client id/secret/refresh
rem token to any file on this machine. It reads them from you right now, in
rem this window and your browser only, and sends the refresh token straight
rem to Google's own token endpoint and then to GitHub's own encrypted
rem secret store -- not even GitHub's own UI can show a secret's value back
rem to you afterwards.

set "REPO=praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF"

where python >nul 2>nul
if errorlevel 1 (
    echo BLOCKED: Python was not found on this machine.
    echo Install it first: https://www.python.org/downloads/
    echo Then double-click this file again. Nothing was changed.
    pause
    exit /b 1
)

where gh >nul 2>nul
if errorlevel 1 (
    echo BLOCKED: GitHub CLI ^(gh^) was not found on this machine.
    echo Install it first: https://cli.github.com/
    echo ^(or run: winget install --id GitHub.cli -e^)
    echo Then double-click this file again. Nothing was changed.
    pause
    exit /b 1
)

echo === 1/2: Checking your GitHub login ===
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
echo === 2/2: Google sign-in, consent, and secret push ===
echo A browser window will open for you to sign in to Google and approve
echo upload access for the Unfortunately Human channel only.
echo.
python "%~dp0..\ch1_youtube_oauth_consent.py"
if errorlevel 1 (
    echo.
    echo BLOCKED: see the message above. Fix it and double-click this file again.
    pause
    exit /b 1
)

echo.
echo DONE.
pause
exit /b 0
