#!/usr/bin/env bash
# One-command setup for a real machine (the owner's laptop or their own
# cloud server) to run this kit's always-on loop. This script installs
# dependencies and starts the local loop; it does NOT and CANNOT do the
# three things that genuinely require the owner's own action (see the
# printed "ACTION REQUIRED" section at the end every time it runs):
#   1. CH1's OAuth/owner key-pairing (needs the owner's own YouTube login).
#   2. CH2's real rights-clearance evidence (needs real proof of licensing,
#      which only the owner -- or whoever actually licensed the assets --
#      can supply; no script may self-attest this).
#   3. Telegram credentials in .env (needs the owner's own Telegram account;
#      see .env.example for the exact 3-step BotFather flow).
#
# Safe to re-run any time; every step is idempotent.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

echo "=== 1/5: Python virtual environment ==="
if [ ! -d ".venv" ]; then
    python3 -m venv .venv
    echo "created .venv"
else
    echo ".venv already exists, reusing it"
fi
# shellcheck disable=SC1091
source .venv/bin/activate

echo
echo "=== 2/5: Installing render + test dependencies ==="
echo "    (numpy, pillow, imageio-ffmpeg, edge-tts, pytest -- all plain PyPI"
echo "    wheels, no GPU, no system package manager, no paid API key)."
pip install --quiet --upgrade pip
# --only-binary=:all: is deliberate: if a future pin ever has no prebuilt
# wheel for this machine's Python, fail fast with a clear "no matching
# distribution" error instead of silently falling back to a from-source
# build that needs a C/Fortran compiler most machines do not have (the
# exact failure mode that broke this install twice before numpy/pillow
# were switched to a version range in requirements-render.txt).
pip install --quiet --only-binary=:all: -r requirements-render.txt -r requirements-dev.txt
echo "done."

echo
echo "=== 3/5: Running the test suite as a sanity gate ==="
echo "    (new/unexpected failures STOP the deploy here -- see"
echo "    scripts/_known_preexisting_test_failures.txt for the short list of"
echo "    already-known, unrelated CH1/CH2 voice-casting issues this does not"
echo "    block on, so the deploy script stays useful instead of permanently red)"
TEST_LOG="$(mktemp)"
python3 -m pytest -q >"$TEST_LOG" 2>&1 || true
# Running the suite can regenerate dashboard/voice-lab.html from current
# state as a side effect; that is a display artifact, not a tracked source
# change, so restore it if this is a git checkout.
git checkout -- dashboard/voice-lab.html 2>/dev/null || true

tail -20 "$TEST_LOG"
# Shared with the Windows installer (scripts/windows/INSTALL-AND-RUN-CH3-IG-FB-KIT.cmd)
# so the two installers cannot silently drift on what counts as "already known".
if ! python3 scripts/windows/_check_known_failures.py "$TEST_LOG"; then
    echo
    echo "!!! NEW TEST FAILURE(S) NOT IN THE KNOWN LIST (above) -- STOPPING. !!!"
    echo "Fix these (or ask for help) before trusting any score below."
    rm -f "$TEST_LOG"
    exit 1
fi
rm -f "$TEST_LOG"
echo "no new failures (any failures above are pre-existing and tracked in scripts/_known_preexisting_test_failures.txt)."

echo
echo "=== 4/5: Real current score for all 5 channels (read-only, no network) ==="
python3 - <<'PYEOF'
import sys
from pathlib import Path
sys.path.insert(0, str(Path("kit-source-v11.23/app/scripts").resolve()))
import importlib.util

def load(name):
    spec = importlib.util.spec_from_file_location(name, Path("kit-source-v11.23/app/scripts") / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

crn = load("channel_readiness_notifier.py")
workboard = crn._read_json(crn.REPO_ROOT / crn.WORKBOARD_REL) or {}
voice_lock = crn._read_json(crn.REPO_ROOT / crn.VOICE_LOCK_REL) or {}
live_gates = {name: crn._load_gate_report(crn.REPO_ROOT, filename) for name, filename in crn._LIVE_GATES}
print(crn.build_readiness_message(workboard, voice_lock, live_gates))
PYEOF

echo
echo "=== 5/5: Starting the live nightly loop in the background ==="
mkdir -p runtime
if [ -f ".env" ] && grep -q "TELEGRAM_BOT_TOKEN=.\+" .env 2>/dev/null; then
    echo "Telegram credentials found in .env -- live notifications are ON."
    export KHATTRI_CHANNEL_READINESS_NOTIFY=1
else
    echo "No Telegram credentials in .env yet -- the loop will still run and"
    echo "write runtime/nightly-status.json locally every cycle, but it will"
    echo "send 0 Telegram messages until you fill in .env (copy .env.example)."
fi

LOG_FILE="runtime/nightly-loop.log"
nohup python3 kit-source-v11.23/app/scripts/nightly_status.py \
    --kit-root kit-source-v11.23 --runtime runtime --watch --interval 300 \
    >> "$LOG_FILE" 2>&1 &
LOOP_PID=$!
echo "$LOOP_PID" > runtime/nightly-loop.pid
echo "Nightly loop started in background, pid=$LOOP_PID, log=$LOG_FILE"
echo "Stop it any time with: kill \$(cat runtime/nightly-loop.pid)"

echo
echo "=== ACTION REQUIRED (nothing further is automatable from code) ==="
echo "1. Telegram: copy .env.example to .env and fill in TELEGRAM_BOT_TOKEN /"
echo "   TELEGRAM_CHAT_ID (3-step BotFather flow is documented inside .env.example)."
echo "2. CH1: finish the owner OAuth/key-pairing step this kit has been blocked on."
echo "3. CH2: supply real, hash-bound rights-clearance evidence per"
echo "   toonbaazi/production/rights-clearance-contract.json -- this also unlocks"
echo "   CH3 and Facebook's remaining milestone, since both depend on it."
echo "Until all three are done, the real score stays below 100 on the affected"
echo "channels -- that is correct, not a bug."
