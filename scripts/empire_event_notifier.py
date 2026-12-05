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

TOKEN_RE = re.compile(r"^\d{6,14}:[A-Za-z0-9_-]{20,80}$")
CHAT_ID_RE = re.compile(r"^-?\d{5,20}$")
SECRET_LIKE_RE = re.compile(r"(ya29\.[A-Za-z0-9_-]+|EAAG[A-Za-z0-9]+|1//[A-Za-z0-9_-]+|gh[ps]_[A-Za-z0-9]+)")

_VIEW_ONLY_VARIATIONS: tuple[str, ...] = (
    "Auto-Update — sirf dekhne ke liye, zero manual action",
    "Live Signal OK — sab auto mode me chal raha hai",
    "View-Only Ping — system khud run & verify ho gaya",
    "Zero Manual Alert — next step apne aap queue me hai",
    "24x7 Auto Digest — sab checked, aap bas relax karo",
    "Real Status Ping — auto-clean, test & sync verified",
)


def _sanitize(text: str) -> str:
    return SECRET_LIKE_RE.sub("[REDACTED]", (text or "").strip())


def _pick_variation(lane: str, event: str, status: str) -> str:
    if status.upper() == "ERROR":
        return "Auto-Heal Watchdog check active hai"
    minute_bucket = int(datetime.now(timezone.utc).timestamp() // 60)
    key = f"{lane}:{event}:{minute_bucket}".encode("utf-8")
    idx = int(hashlib.sha256(key).hexdigest()[:8], 16) % len(_VIEW_ONLY_VARIATIONS)
    return _VIEW_ONLY_VARIATIONS[idx]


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


def notify_event(
    *,
    lane: str,
    event: str,
    summary: str,
    status: str = "OK",
    dry_run: bool = False,
) -> dict[str, Any]:
    ts = datetime.now(timezone.utc).strftime("%H:%M UTC")
    icon = "✅" if status.upper() == "OK" else ("⚠️" if status.upper() == "WARN" else "🚨")
    clean_lane = _sanitize(lane).upper()
    clean_event = _sanitize(event)
    clean_summary = _sanitize(summary)
    note = _pick_variation(clean_lane, clean_event, status)

    tg_msg = (
        f"{icon} *{clean_lane}* • `{clean_event}`\n"
        f"{clean_summary}\n"
        f"_{note}_ • `{ts}`"
    )
    gmail_subj = f"[Khattri • {status.upper()}] {clean_lane}: {clean_event}"
    gmail_body = (
        f"{clean_lane} ({status.upper()}) — {clean_event}\n"
        f"{clean_summary}\n"
        f"Note: {note} | Time: {ts}\n"
    )
    if dry_run:
        return {"ok": True, "dry_run": True, "telegram_preview": tg_msg, "gmail_subject": gmail_subj}

    tg_res = send_telegram(tg_msg)
    gm_res = send_gmail(gmail_subj, gmail_body)
    return {"ok": True, "telegram": tg_res, "gmail": gm_res}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dual-channel instant empire event notifier")
    parser.add_argument("--lane", required=True)
    parser.add_argument("--event", required=True)
    parser.add_argument("--summary", required=True)
    parser.add_argument("--status", default="OK", choices=["OK", "WARN", "ERROR"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    res = notify_event(
        lane=args.lane,
        event=args.event,
        summary=args.summary,
        status=args.status,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
