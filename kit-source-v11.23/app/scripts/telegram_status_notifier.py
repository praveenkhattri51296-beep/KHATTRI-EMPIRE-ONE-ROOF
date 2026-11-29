"""Read-only Telegram status notifier for Khattri Supreme V1.

Reads local runtime status receipts (trading-status.json, auto-updater-status.json)
and sends a clean status card to the Owner's private Telegram chat using
TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from .env.

Safety invariants:
- Read-only: never places orders, never modifies ledgers, never publishes externally.
- If TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is absent, exits cleanly with 0 network calls.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import stat
import unicodedata
from http.client import HTTPException
import urllib.request
from pathlib import Path
from typing import Any


def load_dotenv_file(env_path: Path) -> dict[str, str]:
    raw = _read_local_bytes(env_path)
    if raw is None:
        return {}
    try:
        lines = raw.decode('utf-8').splitlines()
    except UnicodeError:
        return {}
    values: dict[str, str] = {}
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        if not key or key in values:
            return {}
        values[key] = val.strip().strip('"').strip("'")
    return values


MAX_STATUS_BYTES = 256 * 1024


def _read_local_bytes(path: Path) -> bytes | None:
    try:
        path = path.absolute()
        # Check ancestors top-down so a linked directory is never traversed.
        for part in (*reversed(path.parents), path):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                return None
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_STATUS_BYTES:
            return None
        fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns', 'st_nlink')
        before = tuple(getattr(info, key) for key in fields)
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or tuple(getattr(opened, key) for key in fields) != before:
                return None
            raw = stream.read(MAX_STATUS_BYTES + 1)
            after = os.fstat(stream.fileno())
        if (len(raw) != info.st_size or len(raw) > MAX_STATUS_BYTES
                or tuple(getattr(after, key) for key in fields) != before
                or tuple(getattr(path.lstat(), key) for key in fields) != before):
            return None
        return raw
    except (OSError, ValueError, UnicodeError, RecursionError):
        return None


def _read_json(path: Path) -> dict[str, Any]:
    raw = _read_local_bytes(path)
    if raw is None:
        return {}
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_response_object,
                          parse_float=_response_number, parse_constant=_response_number)
        return data if isinstance(data, dict) else {}
    except (ValueError, UnicodeError, RecursionError):
        return {}


def format_status_message(trading: dict[str, Any], updater: dict[str, Any]) -> str:
    feed = trading.get("feed_health", "UNKNOWN")
    regime = trading.get("active_regime", "UNKNOWN")
    readiness = trading.get("readiness_pct")
    readiness_label = (f"{readiness}%" if type(readiness) in (int, float)
                       and 0 <= readiness <= 100 and math.isfinite(readiness) else "UNKNOWN")
    live_orders = trading.get("live_orders", "UNKNOWN")
    stages = trading.get("readiness_stages")
    stages = stages if isinstance(stages, dict) else {}
    live_release = stages.get("live_release", "UNKNOWN")
    oos = stages.get("historical_oos_points", "UNKNOWN")
    oos_target = stages.get("historical_oos_close_target", "UNKNOWN")
    fwd = stages.get("forward_paper_points", "UNKNOWN")
    fwd_target = stages.get("forward_close_target", "UNKNOWN")
    paper_state = trading.get("paper_simulation_state", "UNKNOWN")
    updater_ver = updater.get("current_version", "unknown")
    updater_mode = updater.get("mode", "unknown")

    return (
        "KHATTRI SUPREME V1 - LOCAL SNAPSHOT\n"
        "Freshness and live operation not verified\n"
        f"Feed: {feed} | Regime: {regime}\n"
        f"Paper: {paper_state} | Readiness: {readiness_label}\n"
        f"OOS: {oos}/{oos_target} | Forward: {fwd}/{fwd_target}\n"
        f"Updater: v{updater_ver} ({updater_mode})\n"
        f"Safety: live_orders={live_orders} | live_release={live_release}"
    )


MAX_RESPONSE_BYTES = 64 * 1024


def _response_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('ambiguous provider response')
        result[key] = value
    return result


def _response_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('nonfinite provider response')
    return number


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _message_safe(text: str, token: str = '') -> bool:
    """Reuse the packaged firewall; unavailable or partial scans never send."""
    try:
        if not isinstance(text, str) or (token and token in text):
            return False
        # Keep ordinary Unicode and card line breaks; refuse terminal controls,
        # bidi overrides/isolates and alternate separators that can disguise status.
        if any((unicodedata.category(ch) in ('Cc', 'Zl', 'Zp') and ch != '\n')
               or unicodedata.bidirectional(ch) in
               ('LRE', 'RLE', 'LRO', 'RLO', 'PDF', 'LRI', 'RLI', 'FSI', 'PDI')
               for ch in text):
            return False
        firewall = Path(__file__).absolute().with_name('secret_firewall.py')
        for part in (*reversed(firewall.parents), firewall):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                return False
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return False
        spec = importlib.util.spec_from_file_location('_telegram_secret_firewall', firewall)
        if spec is None or spec.loader is None:
            return False
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        raw = text.encode('utf-8')
        return len(raw) <= module.HEAD_BYTES and module.scan_bytes(raw) == []
    except Exception:
        return False


def send_telegram_message(token: str, chat_id: str, text: str) -> bool:
    if (not isinstance(token, str) or not re.fullmatch(r'[0-9]{1,20}:[A-Za-z0-9_-]{1,200}', token)
            or not isinstance(chat_id, str) or not 0 < len(chat_id) <= 128
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in chat_id)
            or not isinstance(text, str) or not 0 < len(text) <= 4096
            or not _message_safe(text, token)):
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        with opener.open(req, timeout=15) as resp:
            if not 200 <= resp.status < 300:
                return False
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            return False
        body = json.loads(raw.decode('utf-8'), object_pairs_hook=_response_object,
                          parse_float=_response_number, parse_constant=_response_number)
        return isinstance(body, dict) and body.get('ok') is True
    except (OSError, HTTPException, ValueError, UnicodeError, RecursionError):
        return False


def notify_once(runtime_dir: Path, env_path: Path | None = None) -> tuple[bool, str]:
    env_vals = load_dotenv_file(env_path) if env_path else {}
    token = os.environ.get("TELEGRAM_BOT_TOKEN") or env_vals.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID") or env_vals.get("TELEGRAM_CHAT_ID", "")
    trading = _read_json(runtime_dir / "trading-status.json")
    updater = _read_json(runtime_dir / "auto-updater-status.json")
    msg = format_status_message(trading, updater)
    if not _message_safe(msg, token):
        return False, 'KHATTRI SUPREME V1 - status withheld: content safety not verified'
    if not token or not chat_id:
        return False, msg
    ok = send_telegram_message(token, chat_id, msg)
    return ok, msg
