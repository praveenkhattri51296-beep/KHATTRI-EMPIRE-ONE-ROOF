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

import importlib.util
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
PROGRESSION_REL = Path("config/strict-line-progression.json")

# CH3 / Instagram / Facebook each have their own independent, evidence-only
# readiness gate (scripts/ch3_readiness_gate.py, scripts/instagram_readiness_gate.py,
# scripts/facebook_readiness_gate.py). Each is loaded by file path rather than
# imported off sys.path, so this notifier never silently picks up an
# unrelated same-named module.
_LIVE_GATES: tuple[tuple[str, str], ...] = (
    ("CH3", "ch3_readiness_gate.py"),
    ("Instagram", "instagram_readiness_gate.py"),
    ("Facebook", "facebook_readiness_gate.py"),
)


def _load_gate_report(repo_root: Path, filename: str) -> dict[str, Any] | None:
    path = repo_root / "scripts" / filename
    if not path.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location(path.stem, path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        report = module.evaluate(repo_root)
    except Exception:
        return None
    if not isinstance(report, dict):
        return None
    return report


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


def _trading_status(progression: dict[str, Any] | None) -> str:
    """Trading is deliberately never a '.../100' readiness line like the
    platform pillars above -- CANON-FINANCE (config/canon-continuity-registry.json)
    permanently excludes trading/finance from agent access and action, and
    this notifier must not imply there is a progression path toward 100 for
    it. It only ever reports the fixed reserved-placeholder state recorded in
    config/strict-line-progression.json's future_intake.trading, so the owner
    sees it listed alongside the other pillars without inviting anyone to
    "finish" it.
    """
    if not isinstance(progression, dict):
        return "UNKNOWN (progression file missing or malformed)"
    trading = progression.get("future_intake", {}).get("trading") if isinstance(
        progression.get("future_intake"), dict
    ) else None
    if not isinstance(trading, dict) or trading.get("active_work_line") is not False:
        return "UNKNOWN (progression file missing or malformed)"
    state = trading.get("state")
    if not isinstance(state, str) or not state:
        return "UNKNOWN (progression file missing or malformed)"
    return f"{state} [CANON-FINANCE LOCKED - no agent trading/finance action, ever]"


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


def build_readiness_message(
    workboard: dict[str, Any],
    voice_lock: dict[str, Any],
    live_gate_reports: dict[str, dict[str, Any] | None] | None = None,
    progression: dict[str, Any] | None = None,
) -> str:
    live_gate_reports = live_gate_reports or {}
    lines = [
        "\u26a1 KHATTRI SUPREME V1 \u2014 LIVE CHANNEL READINESS \u26a1",
        "Not a live platform check; file-based status only",
        "",
    ]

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

    for name, _filename in _LIVE_GATES:
        report = live_gate_reports.get(name)
        if (
            isinstance(report, dict)
            and type(report.get("earned")) is int
            and type(report.get("possible")) is int
            and report["possible"] > 0
            and isinstance(report.get("state"), str)
        ):
            lines.append(f"{name}: {report['earned']}/{report['possible']} [{report['state']}]")
        else:
            lines.append(f"{name}: UNKNOWN (readiness gate missing or malformed)")

    lines.append(f"Trading: {_trading_status(progression)}")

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
    progression = _read_json(repo_root / PROGRESSION_REL)
    live_gate_reports = {
        name: _load_gate_report(repo_root, filename) for name, filename in _LIVE_GATES
    }
    msg = build_readiness_message(workboard, voice_lock, live_gate_reports, progression)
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
