#!/usr/bin/env python3
"""Dual-Channel Instant Empire Event Notifier (Telegram + Gmail).

Sends concise, secret-safe, real-time notifications whenever autonomous cloud
pipelines complete real work (publish, render, token lifecycle, agent hiring/
self-repair, auto-heal, or workflow errors) so the owner gets instant updates
without having to ask. Never calls Telegram `getUpdates`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import smtplib
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EVENT_DEDUP_STATE_PATH = ROOT / "state" / "telegram-event-dedup.json"
DEFAULT_DEDUP_COOLDOWN_SECONDS = 6 * 3600
TOKEN_RE = re.compile(r"^\d{6,14}:[A-Za-z0-9_-]{20,80}$")
CHAT_ID_RE = re.compile(r"^-?\d{5,20}$")
SECRET_LIKE_RE = re.compile(r"(ya29\.[A-Za-z0-9_-]+|EAAG[A-Za-z0-9]+|1//[A-Za-z0-9_-]+|gh[ps]_[A-Za-z0-9]+)")

_OK_EMOJIS: tuple[str, ...] = ("✅", "⚡", "🚀", "🛸", "🔥", "📡")

_VIEW_ONLY_VARIATIONS: tuple[str, ...] = (
    "View-Only • Zero Manual",
    "Auto Mode ON • Sirf dekhne ke liye",
    "Live Ping • Sab khud run ho gaya",
    "Zero Manual • Next auto step ready",
    "24×7 Auto OK • Tension free raho",
    "Clean & Verified • Auto-Sync Green",
)


def _sanitize(text: str) -> str:
    return SECRET_LIKE_RE.sub("[REDACTED]", (text or "").strip())


def _pick_variation(lane: str, event: str, status: str) -> tuple[str, str]:
    up = status.upper()
    if up == "ERROR":
        return "🚨", "Auto-Heal Watchdog active"
    if up == "WARN":
        return "⚠️", "View-Only • Watch check"
    minute_bucket = int(datetime.now(timezone.utc).timestamp() // 60)
    key = f"{lane}:{event}:{minute_bucket}".encode("utf-8")
    h = int(hashlib.sha256(key).hexdigest()[:8], 16)
    return _OK_EMOJIS[h % len(_OK_EMOJIS)], _VIEW_ONLY_VARIATIONS[(h >> 3) % len(_VIEW_ONLY_VARIATIONS)]


def send_telegram(text: str) -> dict[str, Any]:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not TOKEN_RE.fullmatch(token) or not CHAT_ID_RE.fullmatch(chat_id):
        return {"sent": False, "reason": "telegram_not_configured"}
    payload = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": _sanitize(text)[:3800],
            "parse_mode": "Markdown",
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=payload, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        return {"sent": bool(body.get("ok")), "status": resp.status}
    except Exception as exc:  # noqa: BLE001
        return {"sent": False, "reason": f"{type(exc).__name__}"}


def send_gmail(subject: str, body: str) -> dict[str, Any]:
    sender = os.environ.get("GMAIL_SENDER", "").strip()
    app_pw = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    recipient = os.environ.get("GMAIL_RECIPIENT", "").strip() or sender
    if not (sender and app_pw and recipient):
        return {"sent": False, "reason": "gmail_not_configured"}
    msg = EmailMessage()
    msg["Subject"] = _sanitize(subject)[:160]
    msg["From"] = sender
    msg["To"] = recipient
    msg.set_content(_sanitize(body))
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as smtp:
            smtp.login(sender, app_pw)
            smtp.send_message(msg)
        return {"sent": True}
    except Exception as exc:  # noqa: BLE001
        return {"sent": False, "reason": f"{type(exc).__name__}"}


def _load_event_dedup(state_path: Path = EVENT_DEDUP_STATE_PATH) -> dict[str, Any]:
    if state_path.is_file():
        try:
            doc = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and isinstance(doc.get("recent"), dict):
                return doc
        except (OSError, json.JSONDecodeError):
            pass
    return {"version": 1, "recent": {}}


def _save_event_dedup(doc: dict[str, Any], state_path: Path = EVENT_DEDUP_STATE_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    recent = doc.get("recent") or {}
    if len(recent) > 150:
        # Keep the 150 newest event hashes
        sorted_items = sorted(recent.items(), key=lambda kv: float((kv[1] or {}).get("ts", 0)), reverse=True)[:150]
        doc["recent"] = dict(sorted_items)
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(state_path)


def is_duplicate_event(
    *,
    lane: str,
    event: str,
    summary: str,
    status: str,
    cooldown_seconds: int = DEFAULT_DEDUP_COOLDOWN_SECONDS,
    state_path: Path = EVENT_DEDUP_STATE_PATH,
    now_ts: float | None = None,
) -> tuple[bool, str]:
    now = float(now_ts if now_ts is not None else datetime.now(timezone.utc).timestamp())
    key_raw = f"{lane.strip().upper()}|{event.strip()}|{summary.strip()}|{status.strip().upper()}"
    event_hash = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:24]
    doc = _load_event_dedup(state_path)
    rec = (doc.get("recent") or {}).get(event_hash)
    if isinstance(rec, dict) and (now - float(rec.get("ts") or 0.0)) < cooldown_seconds:
        return True, event_hash
    return False, event_hash


def record_event_sent(
    event_hash: str,
    *,
    lane: str,
    event: str,
    status: str,
    state_path: Path = EVENT_DEDUP_STATE_PATH,
    now_ts: float | None = None,
) -> None:
    now = float(now_ts if now_ts is not None else datetime.now(timezone.utc).timestamp())
    doc = _load_event_dedup(state_path)
    doc.setdefault("recent", {})[event_hash] = {
        "ts": now,
        "lane": lane.strip().upper(),
        "event": event.strip(),
        "status": status.strip().upper(),
    }
    _save_event_dedup(doc, state_path)


def notify_event(
    *,
    lane: str,
    event: str,
    summary: str,
    status: str = "OK",
    dry_run: bool = False,
    force: bool = False,
    dedup_cooldown_seconds: int = DEFAULT_DEDUP_COOLDOWN_SECONDS,
    dedup_state_path: Path = EVENT_DEDUP_STATE_PATH,
) -> dict[str, Any]:
    ts = datetime.now(timezone.utc).strftime("%H:%M UTC")
    clean_lane = _sanitize(lane).upper()
    clean_event = _sanitize(event)
    clean_summary = _sanitize(summary)
    icon, note = _pick_variation(clean_lane, clean_event, status)

    tg_msg = (
        f"{icon} *{clean_lane}* `{clean_event}` — {clean_summary}\n"
        f"👁️ _{note}_ • `{ts}`"
    )
    gmail_subj = f"[{icon} {status.upper()}] {clean_lane}: {clean_event}"
    gmail_body = (
        f"{clean_lane} ({status.upper()}) — {clean_event}: {clean_summary}\n"
        f"{note} | {ts}\n"
    )
    if dry_run:
        return {"ok": True, "dry_run": True, "telegram_preview": tg_msg, "gmail_subject": gmail_subj}

    is_dup, event_hash = is_duplicate_event(
        lane=clean_lane,
        event=clean_event,
        summary=clean_summary,
        status=status,
        cooldown_seconds=dedup_cooldown_seconds,
        state_path=dedup_state_path,
    )
    if is_dup and not force:
        return {
            "ok": True,
            "deduplicated": True,
            "event_hash": event_hash,
            "telegram": {"sent": False, "reason": "telegram_duplicate_suppressed"},
            "gmail": {"sent": False, "reason": "duplicate_suppressed"},
        }

    tg_res = send_telegram(tg_msg)
    gm_res = send_gmail(gmail_subj, gmail_body)
    if tg_res.get("sent") or gm_res.get("sent"):
        record_event_sent(
            event_hash,
            lane=clean_lane,
            event=clean_event,
            status=status,
            state_path=dedup_state_path,
        )
    return {"ok": True, "deduplicated": False, "event_hash": event_hash, "telegram": tg_res, "gmail": gm_res}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dual-channel instant empire event notifier")
    parser.add_argument("--lane", required=True)
    parser.add_argument("--event", required=True)
    parser.add_argument("--summary", required=True)
    parser.add_argument("--status", default="OK", choices=["OK", "WARN", "ERROR"])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    res = notify_event(
        lane=args.lane,
        event=args.event,
        summary=args.summary,
        status=args.status,
        dry_run=args.dry_run,
        force=args.force,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
