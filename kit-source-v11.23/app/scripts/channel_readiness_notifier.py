"""Read-only Telegram readiness notifier for CH1-CH5 (CH1, CH2, CH3, Instagram, Facebook).

Reads the existing, already-reviewed local score files -- it does not compute
or guess scores itself -- and sends one combined readiness card to the
Owner's private Telegram chat using TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID
from .env, reusing the same hardened primitives as telegram_status_notifier.py
(load_dotenv_file, _read_json, _message_safe, send_telegram_message) instead
of re-implementing message safety or delivery.

Safety invariants (inherited from telegram_status_notifier.py):
- Read-only: never writes to config/, never modifies any workboard or lock file.
- Never authorizes, triggers, or simulates a publish action by itself.
- If TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is absent, exits cleanly with 0
  network calls.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from telegram_status_notifier import (  # noqa: F401 (re-exported for callers/tests)
    _message_safe,
    _read_json,
    load_dotenv_file,
    send_telegram_message,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKBOARD_REL = Path("config/ultimate-master-workboard.json")
VOICE_LOCK_REL = Path(
    "toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json"
)

# CH3 / Instagram / Facebook have no build pipeline yet (see
# docs/MULTI-CHANNEL-VOICE-CONTENT-ALIGNMENT.md). These are honest zeros,
# not placeholders waiting on a score file that doesn't exist.
_NOT_BUILT_CHANNELS: tuple[tuple[str, str], ...] = (
    ("CH3", "schedule slot only, no research/decision engine built"),
    ("Instagram", "IG_STANDBY_1 time slot only, no persona/content built"),
    ("Facebook", "FB_STANDBY_1 time slot only, no persona/content built"),
)


def _score_line(workboard: dict[str, Any], name_prefix: str) -> tuple[int, str] | None:
    lines = workboard.get("score_lines")
    if not isinstance(lines, list):
        return None
    for line in lines:
        if not isinstance(line, dict):
            continue
        name = line.get("name")
        earned = line.get("earned")
        state = line.get("state")
        if (
            isinstance(name, str)
            and name.startswith(name_prefix)
            and type(earned) is int
            and 0 <= earned <= 100
            and isinstance(state, str)
        ):
            return earned, state
    return None


def _voice_cast_summary(voice_lock: dict[str, Any]) -> str:
    cast = voice_lock.get("cast")
    if not isinstance(cast, dict):
        return "voice cast: unknown"
    locked = sum(
        1
        for role in cast.values()
        if isinstance(role, dict) and role.get("identity_state") == "OWNER_CONFIRMED_LOCKED"
    )
    return f"voice cast: {locked}/4 locked"


def build_readiness_message(workboard: dict[str, Any], voice_lock: dict[str, Any]) -> str:
    lines = ["CHANNEL READINESS - LOCAL SNAPSHOT", "Not a live platform check; file-based status only", ""]

    ch1 = _score_line(workboard, "CH1")
    if ch1 is not None:
        earned, state = ch1
        lines.append(f"CH1 (YouTube): {earned}/100 [{state}]")
    else:
        lines.append("CH1 (YouTube): UNKNOWN (score file missing or malformed)")

    ch2 = _score_line(workboard, "CH2")
    if ch2 is not None:
        earned, state = ch2
        lines.append(f"CH2 (Toonbaazi): {earned}/100 [{state}] - {_voice_cast_summary(voice_lock)}")
    else:
        lines.append("CH2 (Toonbaazi): UNKNOWN (score file missing or malformed)")

    for name, detail in _NOT_BUILT_CHANNELS:
        lines.append(f"{name}: 0/100 [NOT_BUILT] - {detail}")

    lines.append("")
    lines.append("100/100 on any channel = ready for the owner's one double-click. Below that, still building.")
    return "\n".join(lines)


def notify_channels_once(repo_root: Path, env_path: Path | None = None) -> tuple[bool, str]:
    env_vals = load_dotenv_file(env_path) if env_path else {}
    import os

    token = os.environ.get("TELEGRAM_BOT_TOKEN") or env_vals.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID") or env_vals.get("TELEGRAM_CHAT_ID", "")
    workboard = _read_json(repo_root / WORKBOARD_REL)
    voice_lock = _read_json(repo_root / VOICE_LOCK_REL)
    msg = build_readiness_message(workboard, voice_lock)
    if not _message_safe(msg, token):
        return False, "CHANNEL READINESS - status withheld: content safety not verified"
    if not token or not chat_id:
        return False, msg
    ok = send_telegram_message(token, chat_id, msg)
    return ok, msg


if __name__ == "__main__":
    sent, message = notify_channels_once(REPO_ROOT, REPO_ROOT / ".env")
    print(message)
    print("telegram_sent=" + ("true" if sent else "false"))
