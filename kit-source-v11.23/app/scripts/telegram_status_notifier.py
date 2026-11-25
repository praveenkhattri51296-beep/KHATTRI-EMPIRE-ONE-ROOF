"""Read-only Telegram status notifier for Khattri Supreme V1.

Reads local runtime status receipts (trading-status.json, auto-updater-status.json)
and sends a clean status card to the Owner's private Telegram chat using
TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from .env.

Safety invariants:
- Read-only: never places orders, never modifies ledgers, never publishes externally.
- If TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is absent, exits cleanly with 0 network calls.
"""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any


def load_dotenv_file(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip().strip('"').strip("'")
    return values


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def format_status_message(trading: dict[str, Any], updater: dict[str, Any]) -> str:
    feed = trading.get("feed_health", "UNKNOWN")
    regime = trading.get("active_regime", "UNKNOWN")
    readiness = trading.get("readiness_pct", 0)
    live_orders = trading.get("live_orders", 0)
    live_release = (trading.get("readiness_stages") or {}).get("live_release", "DISABLED")
    stages = trading.get("readiness_stages") or {}
    oos = stages.get("historical_oos_points", 0)
    oos_target = stages.get("historical_oos_close_target", 1000)
    fwd = stages.get("forward_paper_points", 0)
    fwd_target = stages.get("forward_close_target", 50)
    paper_state = trading.get("paper_simulation_state", "DISABLED")
    updater_ver = updater.get("current_version", "unknown")
    updater_mode = updater.get("mode", "unknown")

    return (
        "KHATTRI SUPREME V1 - LIVE STATUS\n"
        f"Feed: {feed} | Regime: {regime}\n"
        f"Paper: {paper_state} | Readiness: {readiness}%\n"
        f"OOS: {oos}/{oos_target} | Forward: {fwd}/{fwd_target}\n"
        f"Updater: v{updater_ver} ({updater_mode})\n"
        f"Safety: live_orders={live_orders} | live_release={live_release}"
    )


def send_telegram_message(token: str, chat_id: str, text: str) -> bool:
    if not token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return 200 <= resp.status < 300


def notify_once(runtime_dir: Path, env_path: Path | None = None) -> tuple[bool, str]:
    env_vals = load_dotenv_file(env_path) if env_path else {}
    token = os.environ.get("TELEGRAM_BOT_TOKEN") or env_vals.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID") or env_vals.get("TELEGRAM_CHAT_ID", "")
    trading = _read_json(runtime_dir / "trading-status.json")
    updater = _read_json(runtime_dir / "auto-updater-status.json")
    msg = format_status_message(trading, updater)
    if not token or not chat_id:
        return False, msg
    ok = send_telegram_message(token, chat_id, msg)
    return ok, msg
