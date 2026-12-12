#!/usr/bin/env python3
"""Per-video Telegram approval gate for CH1 publishing.

This never publishes anything itself. It only:
  1. Sends the owner ONE Telegram message per ready video, with an inline
     "Approve" / "Reject" button pair, and records a pending request keyed
     by the video's own sha256 (so a different video can never reuse an old
     approval).
  2. Polls Telegram for the owner's tap (restricted to the pinned chat id --
     a tap from anyone else is ignored and never recorded as approval).
  3. Exposes `is_approved(video_sha256)` for the real uploader to consult.
     There is deliberately no function here that uploads, schedules, or
     flips a flag for more than the one video hash it was issued for, and
     an approval is single-use (marked consumed once ch1_youtube_publish.py
     acts on it) and expires after MAX_APPROVAL_AGE_SECONDS.

Stdlib only, same validation discipline as telegram_status_notifier.py:
strict token/chat-id/text shape checks, no redirects followed, bounded
response size, no secret ever written to state or logs.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "state" / "ch1-publish-approvals.json"
MAX_STATE_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 256 * 1024
MAX_APPROVAL_AGE_SECONDS = 24 * 3600  # a stale, un-acted-on approval expires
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
    url = f"https://api.telegram.org/bot{token}/{method}"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with _opener().open(req, timeout=15) as resp:
            if not 200 <= resp.status < 300:
                return None
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_RESPONSE_BYTES:
        return None
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(parsed, dict) or parsed.get("ok") is not True:
        return None
    return parsed


def _load_state() -> dict[str, Any]:
    try:
        if STATE_PATH.stat().st_size > MAX_STATE_BYTES:
            return {"version": 1, "requests": {}}
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {"version": 1, "requests": {}}
    if not isinstance(data, dict) or not isinstance(data.get("requests"), dict):
        return {"version": 1, "requests": {}}
    return data


def _save_state(data: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    try:
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    tmp.replace(STATE_PATH)


def request_approval(token: str, chat_id: str, *, video_sha256: str, title: str,
                      description_preview: str) -> bool:
    """Send ONE approval request for this exact video hash. Idempotent: a
    second call for the same hash with a pending/approved record already
    on file is a no-op (never spams a duplicate button)."""
    if not SHA256_RE.fullmatch(video_sha256):
        return False
    if not isinstance(title, str) or not 0 < len(title) <= 200:
        return False
    preview = (description_preview or "")[:300]

    state = _load_state()
    existing = state["requests"].get(video_sha256)
    if existing and existing.get("status") in ("pending", "approved"):
        return True  # already asked / already approved; do not re-ask

    text = (
        "CH1 video ready for your approval\n\n"
        f"Title: {title}\n"
        f"Preview: {preview}\n\n"
        "Tap Approve to publish this exact video, or Reject to cancel it."
    )
    payload = {
        "chat_id": chat_id,
        "text": text,
        "reply_markup": {
            "inline_keyboard": [[
                {"text": "Approve \u2705", "callback_data": f"ch1_approve:{video_sha256}"},
                {"text": "Reject \u274c", "callback_data": f"ch1_reject:{video_sha256}"},
            ]]
        },
    }
    result = _telegram_call(token, "sendMessage", payload)
    if result is None:
        return False
    message = result.get("result")
    if not isinstance(message, dict) or type(message.get("message_id")) is not int:
        return False

    state["requests"][video_sha256] = {
        "status": "pending",
        "title": title,
        "description_preview": preview,
        "requested_at": int(time.time()),
        "message_id": message["message_id"],
        "consumed": False,
    }
    _save_state(state)
    return True


def resend_stale_pending(token: str, chat_id: str) -> int:
    """Owner-forgot safety net: if a pending request has gone unanswered for
    longer than MAX_APPROVAL_AGE_SECONDS, send a fresh reminder message (same
    video, same Approve/Reject buttons, clock reset) instead of letting it
    die or letting a very-late tap bounce into "expired". This NEVER approves
    or publishes anything itself -- it only re-asks. A video the Owner never
    taps still just keeps getting re-asked, forever if necessary."""
    if not TOKEN_RE.fullmatch(token) or not CHAT_ID_RE.fullmatch(str(chat_id)):
        return 0
    state = _load_state()
    now = int(time.time())
    resent = 0
    for video_sha256, record in state["requests"].items():
        if not isinstance(record, dict) or record.get("status") != "pending":
            continue
        requested_at = record.get("requested_at", 0)
        if not isinstance(requested_at, int) or now - requested_at <= MAX_APPROVAL_AGE_SECONDS:
            continue
        title = record.get("title", "")
        preview = record.get("description_preview", "")
        text = (
            "Reminder: CH1 video still waiting for your approval\n\n"
            f"Title: {title}\n"
            f"Preview: {preview}\n\n"
            "Tap Approve to publish this exact video, or Reject to cancel it."
        )
        payload = {
            "chat_id": chat_id,
            "text": text,
            "reply_markup": {
                "inline_keyboard": [[
                    {"text": "Approve \u2705", "callback_data": f"ch1_approve:{video_sha256}"},
                    {"text": "Reject \u274c", "callback_data": f"ch1_reject:{video_sha256}"},
                ]]
            },
        }
        result = _telegram_call(token, "sendMessage", payload)
        if result is None:
            continue
        message = result.get("result")
        if not isinstance(message, dict) or type(message.get("message_id")) is not int:
            continue
        record["requested_at"] = now
        record["message_id"] = message["message_id"]
        resent += 1
    if resent:
        _save_state(state)
    return resent


def poll_approvals(token: str, chat_id: str) -> int:
    """Check Telegram for the owner's tap. Returns how many approval
    records changed state. Only a callback whose chat id exactly equals
    the pinned owner chat_id is ever recorded; anything else is ignored
    without touching state."""
    if not TOKEN_RE.fullmatch(token) or not CHAT_ID_RE.fullmatch(str(chat_id)):
        return 0
    state = _load_state()
    offset = state.get("telegram_update_offset", 0)
    if not isinstance(offset, int) or offset < 0:
        offset = 0

    result = _telegram_call(token, "getUpdates", {"offset": offset, "timeout": 0, "allowed_updates": ["callback_query"]})
    if result is None:
        return 0
    updates = result.get("result")
    if not isinstance(updates, list):
        return 0

    changed = 0
    max_update_id = offset - 1
    now = int(time.time())
    for update in updates:
        if not isinstance(update, dict):
            continue
        update_id = update.get("update_id")
        if isinstance(update_id, int) and update_id > max_update_id:
            max_update_id = update_id
        callback = update.get("callback_query")
        if not isinstance(callback, dict):
            continue
        data = callback.get("data")
        message = callback.get("message")
        from_user = callback.get("from")
        if not isinstance(data, str) or not isinstance(message, dict) or not isinstance(from_user, dict):
            continue
        sender_chat = message.get("chat")
        if not isinstance(sender_chat, dict) or str(sender_chat.get("id")) != str(chat_id):
            continue  # not the owner's chat -- ignore, never record
        match = re.fullmatch(r"(ch1_approve|ch1_reject):([0-9a-f]{64})", data)
        if not match:
            continue
        action, video_sha256 = match.group(1), match.group(2)
        record = state["requests"].get(video_sha256)
        if not record or record.get("status") != "pending":
            continue
        if now - int(record.get("requested_at", 0)) > MAX_APPROVAL_AGE_SECONDS:
            record["status"] = "expired"
        else:
            record["status"] = "approved" if action == "ch1_approve" else "rejected"
            record["decided_at"] = now
        changed += 1
        callback_id = callback.get("id")
        if isinstance(callback_id, str):
            ack_text = "Approved. It will publish shortly." if record["status"] == "approved" else "Rejected / expired. It will not publish."
            _telegram_call(token, "answerCallbackQuery", {"callback_query_id": callback_id, "text": ack_text})

    state["telegram_update_offset"] = max_update_id + 1
    _save_state(state)
    return changed


# Explicit owner opt-out of the per-video Telegram tap, recorded here as a
# named, reversible switch (not a code deletion) per the owner's own
# 2026-12-01 in-conversation decision to auto-publish without a human tap.
# Defaults OFF (safe): the tap is required unless the owner has deliberately
# set this GitHub Actions repo variable/env var to "true". Flip it back to
# unset/"false" at any time to restore the original one-tap-per-video gate;
# no code change is needed either way.
AUTO_APPROVE_ENV = "CH1_AUTOPILOT_AUTO_APPROVE"


def auto_approve_enabled() -> bool:
    """Public so callers that only have a manifest entry (and no local
    Telegram-approval state -- e.g. a separate poller run that restored a
    different run's artifact but never had that run's local approval-gate
    state file) can still correctly treat every pending video as approved
    when the owner has explicitly turned this switch on.

    Yields to the owner publish lock. The switch is a GitHub Actions variable:
    nobody can read its value from the code, it leaves no reviewable record, and
    it was confirmed live as AUTOAPPROVE=true while the owner had said no public
    publishing. So an on switch is not sufficient on its own -- the reviewed lock
    file must also authorize this lane. While the lock is LOCKED this returns
    False, is_approved() never promotes a pending record to approved, and
    publish_approved() leaves every pending video pending. That is the intended
    state: videos wait, they do not leak out.
    """
    if os.environ.get(AUTO_APPROVE_ENV, "").strip().lower() != "true":
        return False
    try:
        from scripts import owner_publish_lock  # local: keeps import cost off cold paths
        verdict = owner_publish_lock.evaluate("ch1")
    except Exception:  # noqa: BLE001 - an unreadable lock is not an approval
        return False
    return verdict.get("authorized") is True


def is_approved(video_sha256: str) -> bool:
    """The only function the real uploader should consult. True exactly
    once per approved, not-yet-consumed, not-expired video hash -- or,
    when the owner has explicitly set CH1_AUTOPILOT_AUTO_APPROVE=true,
    true for any pending, not-yet-consumed video (auto-approved in place,
    still recorded in state so mark_consumed/dedup behave identically)."""
    if not SHA256_RE.fullmatch(video_sha256):
        return False
    state = _load_state()
    record = state["requests"].get(video_sha256)
    if not record or record.get("consumed"):
        return False
    if record.get("status") == "pending" and auto_approve_enabled():
        record["status"] = "approved"
        record["auto_approved"] = True
        record["decided_at"] = int(time.time())
        _save_state(state)
    if record.get("status") != "approved":
        return False
    if int(time.time()) - int(record.get("decided_at", 0)) > MAX_APPROVAL_AGE_SECONDS:
        return False
    return True


def record_auto_approval(video_sha256: str, title: str = "") -> bool:
    """Record the Owner's standing auto-approve decision (the named,
    reversible CH1_AUTOPILOT_AUTO_APPROVE switch -- see runbook section 11)
    for ONE exact video hash in this runner's local approval state.

    Why this exists: ch1_youtube_publish.publish() -- the repo's only upload
    path -- re-checks is_approved(video_sha256) before any network call, and
    is_approved() deliberately refuses any hash that has no request record
    at all on this runner (it never blanket-approves unknown hashes, even
    with the switch on). A separate ch1-publish-approved.yml poller run
    restores the producer's runtime/ video+manifest artifact but NEVER the
    producer run's local state/ch1-publish-approvals.json (runbook section
    11.1), so without a record here every restored pending video was
    PublishRefused -- which, since the poller reports ok=not-failed, turned
    every poll run red (runbook section 11.2).

    This is the Owner's existing switch doing its documented job, not a new
    bypass or flag: it does nothing unless auto_approve_enabled() is true,
    it records exactly the sha the orchestrator is about to publish, and the
    publisher's untouched is_approved() chokepoint still gates the upload --
    sha-bound, single-use (mark_consumed) and 24h-expiring as always. A
    firmer decision is never overridden: an explicit "rejected" tap or an
    already "consumed" approval makes this a no-op returning False, and a
    real Owner tap's approved record is left byte-for-byte alone. With the
    switch off, nothing is ever written and the per-video Telegram tap
    remains the only path to an approval record.
    """
    if not auto_approve_enabled():
        return False
    if not SHA256_RE.fullmatch(video_sha256):
        return False
    state = _load_state()
    record = state["requests"].get(video_sha256)
    now = int(time.time())
    if isinstance(record, dict):
        if record.get("consumed") or record.get("status") == "rejected":
            return False  # a firmer decision wins; never resurrect or replay
        if record.get("status") == "approved" and not record.get("auto_approved"):
            return True  # a real Owner tap already covers this; leave it alone
        # No record, a pending request, or a stale auto-approval (e.g. this
        # video was quota-deferred): record/refresh the auto-approval so the
        # 24h expiry window runs from THIS run's decision, exactly like the
        # in-place promotion is_approved() does for pending records.
        record["status"] = "approved"
        record["auto_approved"] = True
        record["decided_at"] = now
    else:
        state["requests"][video_sha256] = {
            "status": "approved",
            "title": (title or "")[:200],
            "description_preview": "",
            "requested_at": now,
            "message_id": None,
            "auto_approved": True,
            "decided_at": now,
            "consumed": False,
        }
    _save_state(state)
    return True


def notify(token: str, chat_id: str, text: str) -> None:
    """One-way FYI message -- no button, no reply expected, nothing to act
    on. Used for auto-approved publishes so the owner still sees what went
    live without being asked to check or approve anything. Best-effort:
    a delivery failure here never blocks or reverses the publish."""
    if not TOKEN_RE.fullmatch(token) or not CHAT_ID_RE.fullmatch(str(chat_id)):
        return
    _telegram_call(token, "sendMessage", {"chat_id": chat_id, "text": (text or "")[:4000]})


def mark_consumed(video_sha256: str) -> None:
    """Call this immediately after a successful upload so the same
    approval can never be replayed for a different upload attempt."""
    state = _load_state()
    record = state["requests"].get(video_sha256)
    if record:
        record["consumed"] = True
        _save_state(state)


def is_published(video_sha256: str) -> bool:
    """True exactly when this runner's approval state shows this exact video
    hash was ALREADY published -- its approval record is consumed, which
    mark_consumed() only does after a successful upload.

    This is the cross-run dedup ledger for the ch1-publish-approved.yml
    poller (runbook section 11.2): that job persists the approvals state to
    git, but the producer artifact it restores is an immutable stale
    snapshot whose pending-videos.json still lists every video the producer
    requested -- including ones an earlier poll run already published. The
    orchestrator checks this BEFORE attempting anything, so an already-out
    video is skipped quietly instead of being re-attempted (the publisher's
    pinned consumed check would refuse it, and a refused publish turns the
    whole poll run red). Switch-independent on purpose: consumed means the
    exact bytes went out, with the auto-approve switch on or off."""
    if not SHA256_RE.fullmatch(video_sha256):
        return False
    record = _load_state()["requests"].get(video_sha256)
    return bool(record) and bool(record.get("consumed"))


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--poll", action="store_true", help="Check Telegram for a new owner tap")
    parser.add_argument("--status", metavar="SHA256", help="Print approval status for one video hash")
    args = parser.parse_args(argv)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if args.poll:
        if not token or not chat_id:
            print(json.dumps({"ok": False, "reason": "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set"}))
            return 1
        changed = poll_approvals(token, chat_id)
        print(json.dumps({"ok": True, "changed": changed}))
        return 0
    if args.status:
        print(json.dumps({"ok": True, "video_sha256": args.status, "approved": is_approved(args.status)}))
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
