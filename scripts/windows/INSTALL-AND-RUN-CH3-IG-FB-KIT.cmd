@echo off
setlocal EnableExtensions
rem Double-click entry point for a Windows laptop: Windows equivalent of
rem scripts/deploy_all_channels.sh, for the CH3/Instagram/Facebook render
rem pipeline specifically (scripts/viseme_timing_engine.py,
rem scripts/ch3_asset_render_engine.py, the 5-channel Telegram notifier).
rem
rem This is intentionally separate from this repo's existing numbered
rem "ONE-TAP" CH1/CH2 kit (0-ONE-TAP-V1.cmd etc. under kit-source-v11.23/):
rem that kit is a carefully reviewed, narrowly-scoped CH1/CH2 resume entry
rem that explicitly must never install new dependencies or start new tasks.
rem This file does install dependencies (a venv + a few PyPI wheels) and is
rem scoped to the newer CH3/IG/FB work only, so it stays a separate file
rem rather than being folded into that reviewed kit.
rem
rem What this CANNOT do, by design, same as the Linux/macOS version:
rem   1. Pair your YouTube OAuth for CH1 -- that needs your own login.
rem   2. Supply CH2's real rights-clearance evidence -- no script may
rem      self-attest licensing on your behalf.
rem   3. Create your Telegram bot token -- that needs your own Telegram
rem      account (see ..\..\.env.example for the exact 3-step flow).
cd /d "%~dp0..\.."

echo === 1/5: Python check ===
set "PY_CMD="
where py >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3"
if defined PY_CMD goto py_found
where python >nul 2>nul
if not errorlevel 1 set "PY_CMD=python"
if defined PY_CMD goto py_found
echo BLOCKED: Python 3.10+ was not found on this machine. Install it from
echo https://www.python.org/downloads/ (check "Add python.exe to PATH"
echo during setup), then double-click this file again. Nothing was changed.
pause
exit /b 1
:py_found
echo Found: %PY_CMD%

echo.
echo === 2/5: Virtual environment ===
if exist ".venv\Scripts\python.exe" (
    echo .venv already exists, reusing it.
) else (
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo BLOCKED: could not create .venv. Nothing was changed.
        pause
        exit /b 1
    )
    echo created .venv
)

echo.
echo === 3/5: Installing render + test dependencies ===
echo     (numpy, pillow, imageio-ffmpeg, edge-tts, pytest -- plain PyPI
echo     wheels, no GPU, no paid API key)
".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
rem --only-binary=:all: is deliberate: if a future pin ever has no prebuilt
rem wheel for this machine's Python, fail fast with a clear "no matching
rem distribution" error instead of silently trying to compile from source,
rem which needs a C/Fortran compiler most Windows laptops do not have (the
rem exact failure that broke this install before numpy/pillow were switched
rem to a version range in requirements-render.txt).
".venv\Scripts\python.exe" -m pip install --quiet --only-binary=:all: -r requirements-render.txt -r requirements-dev.txt
if errorlevel 1 (
    echo BLOCKED: dependency install failed -- this almost always means no
    echo matching pre-built package exists for your exact Python version.
    echo Try installing Python 3.11, 3.12 or 3.13 from python.org instead,
    echo then double-click this file again. Nothing further was run.
    pause
    exit /b 1
)
echo done.

echo.
echo === 4/5: Running the test suite as a sanity gate ===
echo     (new/unexpected failures stop here -- see
echo     scripts\_known_preexisting_test_failures.txt for the already-known,
echo     unrelated CH1/CH2 issues this does not block on)
".venv\Scripts\python.exe" -m pytest -q > "%TEMP%\ch3_ig_fb_test_log.txt" 2>&1
type "%TEMP%\ch3_ig_fb_test_log.txt"
".venv\Scripts\python.exe" scripts\windows\_check_known_failures.py "%TEMP%\ch3_ig_fb_test_log.txt"
if errorlevel 1 (
    echo.
    echo !!! NEW TEST FAILURE^(S^) NOT IN THE KNOWN LIST -- STOPPING. !!!
    echo Fix these ^(or ask for help^) before trusting any score below.
    del "%TEMP%\ch3_ig_fb_test_log.txt" >nul 2>nul
    pause
    exit /b 1
)
del "%TEMP%\ch3_ig_fb_test_log.txt" >nul 2>nul
echo no new failures.

echo.
echo === 5/5: Real current score for all 5 channels ^(read-only, no network^) ===
".venv\Scripts\python.exe" kit-source-v11.23\app\scripts\channel_readiness_notifier.py

echo.
echo === ACTION REQUIRED (nothing further is automatable from code) ===
echo 1. Telegram: copy .env.example to .env and fill in TELEGRAM_BOT_TOKEN /
echo    TELEGRAM_CHAT_ID (see .env.example for the 3-step BotFather flow).
echo 2. CH1: finish the owner OAuth/key-pairing step this kit has been
echo    blocked on (see kit-source-v11.23's own CH1 tools for that).
echo 3. CH2: supply real, hash-bound rights-clearance evidence per
echo    toonbaazi\production\rights-clearance-contract.json -- this also
echo    unlocks CH3 and Facebook's remaining milestone.
echo.
echo To start the live 24/7 status loop now in this window, run:
echo     .venv\Scripts\python.exe kit-source-v11.23\app\scripts\nightly_status.py --kit-root kit-source-v11.23 --runtime runtime --watch --interval 300
echo (closing this window stops it; see docs for running it as a background
echo Windows task instead, same convention as this kit's existing
echo 3-INSTALL-WINDOWS-AUTOSTART.cmd for the CH1/CH2 side.)
pause
