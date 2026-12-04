#!/usr/bin/env python3
"""Telegram 1-Tap Unlist Approval Gate for Underperforming Videos.

Works strictly with `scripts/video_performance_self_improver.py`:
  - Only videos classified as `UNDERPERFORMER_GHATIYA` after full CTR + retention
    audit can be staged for owner 1-tap `Unlist` or `Keep Public`.
  - Records root-cause lessons to `runtime/self-improve/learnings.json` so
    the creative team avoids repeating the same hook/packaging mistake.
  - Fail-closed: NEVER unlists any live YouTube video without an explicit
    owner callback tap (`auto_unlist_live_youtube: false`).
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "state" / "ch1-unlist-approvals.json"
LEARNINGS_PATH = ROOT / "runtime" / "self-improve" / "learnings.json"
TOKEN_RE = re.compile(r"[0-9]{1,20}:[A-Za-z0-9_-]{1,200}")
CHAT_ID_RE = re.compile(r"-?[1-9][0-9]{0,19}")
VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{4,32}")


def _load_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return dict(default)


def record_self_improve_learning(graded_item: dict[str, Any], *, learnings_path: Path = LEARNINGS_PATH) -> dict[str, Any]:
    """Persist root-cause lessons from a graded video so future scripts/hooks improve."""
    data = _load_json(learnings_path, {"version": 1, "entries": []})
    entries: list[dict[str, Any]] = list(data.get("entries") or [])
    vid = str(graded_item.get("video_id") or "")
    entry = {
        "video_id": vid,
        "title": str(graded_item.get("title") or ""),
        "verdict": str(graded_item.get("verdict") or ""),
        "ctr_pct": graded_item.get("ctr_pct"),
        "avg_retention_pct": graded_item.get("avg_retention_pct"),
        "lessons": list(graded_item.get("lessons") or []),
        "recorded_at_epoch": int(time.time()),
    }
    entries = [e for e in entries if e.get("video_id") != vid]
    entries.append(entry)
    data["entries"] = entries[-200:]
    learnings_path.parent.mkdir(parents=True, exist_ok=True)
    learnings_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return entry


def build_unlist_tap_payload(chat_id: str, graded_item: dict[str, Any]) -> dict[str, Any] | None:
    vid = str(graded_item.get("video_id") or "")
    if not VIDEO_ID_RE.fullmatch(vid):
        return None
    if graded_item.get("verdict") != "UNDERPERFORMER_GHATIYA":
        return None
    lessons = "; ".join(graded_item.get("lessons") or ["Low CTR & retention"])
    text = (
        f"🧹 *Bhai / Owner Khattri — Low-Performance Alert*\n"
        f"Video: `{graded_item.get('title', vid)}` (`{vid}`)\n"
        f"Stats: CTR `{graded_item.get('ctr_pct', 0)}%` | Retention `{graded_item.get('avg_retention_pct', 0)}%`\n"
        f"Team Finding: _{lessons}_\n\n"
        "Security Team ne lessons save kar liye hain. Kya is video ko *Unlist* karein?"
    )
    return {
        "chat_id": str(chat_id),
        "text": text,
        "parse_mode": "Markdown",
        "reply_markup": {
            "inline_keyboard": [[
                {"text": "Unlist Karo ✅", "callback_data": f"yt_unlist_yes:{vid}"},
                {"text": "Public Rakho ❌", "callback_data": f"yt_unlist_no:{vid}"},
            ]]
        },
    }


def request_unlist_approval(
    token: str,
    chat_id: str,
    graded_item: dict[str, Any],
    *,
    state_path: Path = STATE_PATH,
    learnings_path: Path = LEARNINGS_PATH,
) -> dict[str, Any]:
    if graded_item.get("verdict") != "UNDERPERFORMER_GHATIYA":
        return {"sent": False, "reason": "not_underperformer"}
    record_self_improve_learning(graded_item, learnings_path=learnings_path)
    payload = build_unlist_tap_payload(chat_id, graded_item)
    if payload is None or not TOKEN_RE.fullmatch(token or "") or not CHAT_ID_RE.fullmatch(str(chat_id or "")):
        return {"sent": False, "reason": "telegram_credentials_not_configured", "learning_saved": True}

    state = _load_json(state_path, {"version": 1, "requests": {}})
    vid = str(graded_item.get("video_id"))
    if state["requests"].get(vid, {}).get("status") in ("pending", "approved_unlist", "kept_public"):
        return {"sent": True, "deduped": True, "learning_saved": True}

    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        if body.get("ok"):
            state["requests"][vid] = {"status": "pending", "requested_at": int(time.time())}
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
            return {"sent": True, "learning_saved": True}
    except Exception as exc:
        return {"sent": False, "reason": f"{type(exc).__name__}: {exc}", "learning_saved": True}
    return {"sent": False, "reason": "telegram_rejected", "learning_saved": True}


def main() -> int:
    print(json.dumps({"schema": "KHATTRI_UNLIST_1TAP_GATE_V1", "auto_unlist_live_youtube": False}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
