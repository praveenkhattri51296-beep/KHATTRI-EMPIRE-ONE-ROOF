#!/usr/bin/env python3
"""CH2 per-episode publish-approval record, for episodes AFTER the one-time
EP01 sample-clip accept.

Per the owner's own words (recorded verbatim in
toonbaazi/production/owner-autonomy-grant.json): accepting the ONE EP01
sample clip via Telegram is the owner's explicit, one-time signal to run
every subsequent episode "fully autonomous 24/7" with "no further
per-episode human tap". That means this gate must NOT behave like
scripts/ch1_telegram_publish_gate.py's default mode (send a button, wait
for a tap) for every single episode -- that would silently re-impose a
per-episode checkpoint the owner explicitly said not to keep.

So the only two states this gate can be in are:
  * autonomy NOT unlocked (scripts.ch2_telegram_clip_gate.autonomy_unlocked()
    is False) -> every episode is refused, full stop. Nothing before the
    first accepted clip ever auto-publishes.
  * autonomy unlocked -> each new, not-yet-consumed video hash is recorded
    as "auto_approved" the moment is_approved() is first asked about it,
    and a one-way FYI Telegram message is sent (best-effort, never blocks
    or reverses the publish) so the owner always sees what went out even
    though nothing is asked of them.

Still dedups and expires exactly like CH1's gate: a given video hash can
only ever be consumed once, and an unconsumed auto-approval record expires
after MAX_APPROVAL_AGE_SECONDS so a long-stale, never-actually-uploaded
"approval" can't be replayed against a since-changed pipeline.
"""
from __future__ import annotations

import json
import re
import stat
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from scripts import ch2_telegram_clip_gate as clip_gate  # noqa: E402

STATE_PATH = ROOT / "state" / "ch2-episode-publish-approvals.json"
MAX_STATE_BYTES = 256 * 1024
MAX_APPROVAL_AGE_SECONDS = 7 * 24 * 3600
TOKEN_RE = re.compile(r"[0-9]{1,20}:[A-Za-z0-9_-]{1,200}")
CHAT_ID_RE = re.compile(r"-?[1-9][0-9]{0,19}")
SHA256_RE = re.compile(r"[0-9a-f]{64}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # noqa: D401 - stdlib override
        return None


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _telegram_call(token: str, method: str, payload: dict) -> dict | None:
    if not TOKEN_RE.fullmatch(token):
        return None
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/{method}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with _opener().open(req, timeout=15) as resp:
            body = resp.read(MAX_STATE_BYTES)
        return json.loads(body.decode("utf-8"))
    except Exception:
        return None


def _load_state() -> dict[str, Any]:
    if not STATE_PATH.is_file() or STATE_PATH.stat().st_size > MAX_STATE_BYTES:
        return {"episodes": {}}
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"episodes": {}}
    if not isinstance(data, dict) or not isinstance(data.get("episodes"), dict):
        return {"episodes": {}}
    return data


def _save_state(data: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        STATE_PATH.chmod(stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def is_approved(video_sha256: str) -> bool:
    """The only function scripts/ch2_youtube_publish.py should consult.

    Fail-closed: anything other than a clean, live autonomy_unlocked()==True
    plus a well-formed hash returns False.
    """
    if not SHA256_RE.fullmatch(video_sha256):
        return False
    try:
        if not clip_gate.autonomy_unlocked():
            return False
    except Exception:
        return False

    state = _load_state()
    record = state["episodes"].get(video_sha256)
    if record and record.get("consumed"):
        return False
    if not record:
        record = {
            "status": "auto_approved",
            "auto_approved": True,
            "decided_at": int(time.time()),
            "consumed": False,
            "basis": "owner EP01 sample-clip accept unlocked CH2 full autonomy; no further per-episode tap required",
        }
        state["episodes"][video_sha256] = record
        _save_state(state)
    if int(time.time()) - int(record.get("decided_at", 0)) > MAX_APPROVAL_AGE_SECONDS:
        return False
    return True


def notify(token: str, chat_id: str, text: str) -> None:
    """One-way FYI, best-effort, never blocks or reverses a publish."""
    if not TOKEN_RE.fullmatch(token) or not CHAT_ID_RE.fullmatch(str(chat_id)):
        return
    _telegram_call(token, "sendMessage", {"chat_id": chat_id, "text": (text or "")[:4000]})


def mark_consumed(video_sha256: str) -> None:
    state = _load_state()
    record = state["episodes"].get(video_sha256)
    if record:
        record["consumed"] = True
        _save_state(state)


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", metavar="SHA256", help="Print approval status for one video hash")
    args = parser.parse_args(argv)
    if args.status:
        print(json.dumps({
            "video_sha256": args.status,
            "autonomy_unlocked": clip_gate.autonomy_unlocked(),
            "is_approved": is_approved(args.status),
        }, indent=2))
        return 0
    print(json.dumps({"autonomy_unlocked": clip_gate.autonomy_unlocked()}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
