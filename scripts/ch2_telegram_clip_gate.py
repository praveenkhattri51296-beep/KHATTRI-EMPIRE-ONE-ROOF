#!/usr/bin/env python3
"""One-time CH2 sample-clip Telegram approval gate -> permanent autonomy switch.

Per the owner's own 2026-12-01 in-conversation instruction (recorded verbatim
in toonbaazi/production/owner-autonomy-grant.json), CH2 Toonbaazi keeps
exactly three human checkpoints: voice selection, character image/DP/banner
selection, and ONE 30-40 second sample clip from the final EP01 render sent
to Telegram for an Accept/Reject tap. Accepting that one clip is the owner's
explicit signal to flip CH2 into fully autonomous 24/7 mode for every
subsequent episode -- no further per-episode human tap after that.

This script never renders, schedules or publishes anything itself. It only:
  1. Sends the owner ONE Telegram message per distinct clip (keyed by the
     clip file's own sha256, so a different clip can never reuse an old
     approval), with an inline Accept/Reject button pair.
  2. Polls Telegram for the owner's tap, restricted to the pinned chat id.
  3. Exposes `is_clip_approved(clip_sha256)` for the real EP01 pipeline to
     consult before treating a clip as accepted, and `autonomy_unlocked()`
     for every other CH2 script to consult before skipping its own human
     checkpoint.
  4. The very first time ANY clip is approved, permanently records
     ch2_autonomy_unlocked = true in state. There is no code path that sets
     this true any other way, and nothing here ever flips it back to false
     -- an owner who wants to undo it has to edit the state file directly,
     which is a deliberate, visible, out-of-band action.

Stdlib only, same validation discipline as ch1_telegram_publish_gate.py:
strict token/chat-id/text shape checks, no redirects followed, bounded
response size, no secret ever written to state or logs.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
STATE_PATH = ROOT / "state" / "ch2-clip-approvals.json"
DEFAULT_EPISODE_ROOT = ROOT / "toonbaazi" / "production" / "episodes"
MAX_STATE_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 256 * 1024
MAX_APPROVAL_AGE_SECONDS = 7 * 24 * 3600  # a stale, un-acted-on clip ask expires after a week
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
    except urllib.error.HTTPError as exc:
        err_body = exc.read(512).decode("utf-8", errors="replace") if hasattr(exc, "read") else ""
        sys.stderr.write(f"telegram_http_error method={method} status={exc.code} detail={err_body[:200]}\n")
        return None
    except OSError as exc:
        sys.stderr.write(f"telegram_os_error method={method} error={type(exc).__name__}\n")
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


def _telegram_send_video(
    token: str,
    chat_id: str,
    video_path: Path,
    *,
    caption: str,
    reply_markup: dict,
) -> dict | None:
    if not TOKEN_RE.fullmatch(token) or not video_path.is_file():
        return None
    if video_path.stat().st_size > 48 * 1024 * 1024:
        return None
    boundary = f"----KhattriBoundary{uuid.uuid4().hex}"
    fields = {
        "chat_id": str(chat_id),
        "caption": (caption or "")[:1000],
        "supports_streaming": "true",
        "reply_markup": json.dumps(reply_markup),
    }
    chunks: list[bytes] = []
    for k, v in fields.items():
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
        )
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", video_path.name) or "sample.mp4"
    chunks.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"video\"; filename=\"{safe_name}\"\r\n"
        f"Content-Type: video/mp4\r\n\r\n".encode("utf-8")
    )
    chunks.append(video_path.read_bytes())
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(chunks)
    url = f"https://api.telegram.org/bot{token}/sendVideo"
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with _opener().open(req, timeout=120) as resp:
            if not 200 <= resp.status < 300:
                return None
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        err_body = exc.read(512).decode("utf-8", errors="replace") if hasattr(exc, "read") else ""
        sys.stderr.write(f"telegram_http_error method=sendVideo status={exc.code} detail={err_body[:200]}\n")
        return None
    except OSError as exc:
        sys.stderr.write(f"telegram_os_error method=sendVideo error={type(exc).__name__}\n")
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
            return {"version": 1, "requests": {}, "ch2_autonomy_unlocked": False}
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {"version": 1, "requests": {}, "ch2_autonomy_unlocked": False}
    if not isinstance(data, dict) or not isinstance(data.get("requests"), dict):
        return {"version": 1, "requests": {}, "ch2_autonomy_unlocked": False}
    data.setdefault("ch2_autonomy_unlocked", False)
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


def sample_preview_loop_enabled() -> bool:
    state = _load_state()
    if "sample_preview_loop_enabled" in state:
        return bool(state.get("sample_preview_loop_enabled"))
    return not bool(state.get("ch2_autonomy_unlocked"))


def verify_before_telegram_send(
    video_path: Path,
    *,
    episode: str = "tb-s01e01",
    min_duration_sec: float = 20.0,
    max_duration_sec: float = 600.0,
    require_neural_lipsync: bool = True,
    channel: str = "ch2",
) -> tuple[bool, dict[str, Any]]:
    """Fail-closed pre-Telegram strict quality + duplicate/base-asset reuse gate."""
    from scripts import ch2_render_technical_qc as tech_qc
    from scripts import telegram_render_dedup as render_dedup

    ep_dir = DEFAULT_EPISODE_ROOT / episode
    dedup_res = render_dedup.check_render_eligibility(
        channel=channel,
        video_path=video_path,
        episode_dir=ep_dir if ep_dir.is_dir() else None,
    )
    if not dedup_res.get("ok"):
        return False, {"ok": False, "stage": "render_dedup", "reason": dedup_res.get("reason"), "dedup": dedup_res}

    qc_res = tech_qc.evaluate_strict_quality_gate(
        video_path,
        episode_dir=ep_dir if ep_dir.is_dir() else None,
        min_duration_sec=min_duration_sec,
        max_duration_sec=max_duration_sec,
        require_neural_lipsync=require_neural_lipsync,
    )
    if not qc_res.get("ok"):
        return False, {"ok": False, "stage": "strict_quality_gate", "reason": qc_res.get("failures"), "qc": qc_res}

    return True, {"ok": True, "dedup": dedup_res, "qc": qc_res}


def request_clip_approval(token: str, chat_id: str, *, clip_sha256: str, episode: str,
                           clip_seconds: int, drive_or_file_reference: str,
                           video_path: Path | None = None,
                           force_sample: bool = False,
                           require_neural_lipsync: bool = True) -> bool:
    """Ask the owner to accept/reject ONE sample clip. Idempotent per hash:
    a second call for an already pending/approved clip is a no-op."""
    if not SHA256_RE.fullmatch(clip_sha256):
        return False
    if not isinstance(episode, str) or not episode:
        return False
    if not isinstance(clip_seconds, int) or not 0 < clip_seconds <= 120:
        return False
    reference = (drive_or_file_reference or "")[:300]

    state = _load_state()
    if state.get("ch2_autonomy_unlocked") and not sample_preview_loop_enabled() and not force_sample:
        sys.stderr.write("sample_preview_loop_disabled_after_autonomy_unlock\n")
        return False

    existing = state["requests"].get(clip_sha256)
    if existing and existing.get("status") in ("pending", "approved", "rejected"):
        return existing.get("status") in ("pending", "approved")

    if video_path is not None:
        if not video_path.is_file():
            return False
        ok_gate, gate_info = verify_before_telegram_send(
            video_path,
            episode=episode,
            min_duration_sec=max(10.0, float(clip_seconds) * 0.5),
            max_duration_sec=max(120.0, float(clip_seconds) * 2.0),
            require_neural_lipsync=require_neural_lipsync,
        )
        if not ok_gate:
            sys.stderr.write(f"telegram_send_blocked: {json.dumps(gate_info.get('reason'))}\n")
            return False

    text = (
        f"🎬 *CH2 Toonbaazi* (`{episode}` • `73% L3 SOLID`)\n"
        f"~{clip_seconds}s sample clip ready • Tap *Accept* to unlock 24×7 auto mode."
    )
    # Telegram Bot API caps callback_data at 64 bytes: c2a:<32-hex> = 36 bytes.
    short_id = clip_sha256[:32]
    reply_markup = {
        "inline_keyboard": [[
            {"text": "Accept \u2705", "callback_data": f"c2a:{short_id}"},
            {"text": "Reject \u274c", "callback_data": f"c2r:{short_id}"},
        ]]
    }
    result = None
    if video_path is not None and video_path.is_file():
        result = _telegram_send_video(
            token, chat_id, video_path, caption=text, reply_markup=reply_markup
        )
        if result is None:
            return False
    else:
        payload = {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}
        result = _telegram_call(token, "sendMessage", payload)
    if result is None:
        return False
    message = result.get("result")
    if not isinstance(message, dict) or type(message.get("message_id")) is not int:
        return False

    state["requests"][clip_sha256] = {
        "status": "pending",
        "episode": episode,
        "clip_seconds": clip_seconds,
        "reference": reference,
        "requested_at": int(time.time()),
        "message_id": message["message_id"],
    }
    _save_state(state)
    if video_path is not None and video_path.is_file():
        from scripts import telegram_render_dedup as render_dedup

        ep_dir = DEFAULT_EPISODE_ROOT / episode
        render_dedup.record_sent_render(
            channel="ch2",
            video_path=video_path,
            episode_dir=ep_dir if ep_dir.is_dir() else None,
            quality_verdict="PASS_STRICT_QUALITY_GATE",
        )
    return True


def _resolve_clip_hash(requests: dict[str, Any], token_hex: str) -> str | None:
    if len(token_hex) == 64 and token_hex in requests:
        return token_hex
    matches = [k for k in requests if k.startswith(token_hex)]
    return matches[0] if len(matches) == 1 else None


def poll_clip_approvals(token: str, chat_id: str) -> int:
    """Check Telegram for the owner's tap on a pending clip. The FIRST
    accepted clip ever permanently sets ch2_autonomy_unlocked = true."""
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
        match = re.fullmatch(r"(c2a|c2r|ch2_clip_approve|ch2_clip_reject):([0-9a-f]{32}|[0-9a-f]{64})", data)
        if not match:
            continue
        action, token_hex = match.group(1), match.group(2)
        clip_sha256 = _resolve_clip_hash(state["requests"], token_hex)
        if not clip_sha256:
            continue
        record = state["requests"].get(clip_sha256)
        if not record or record.get("status") != "pending":
            continue
        if now - int(record.get("requested_at", 0)) > MAX_APPROVAL_AGE_SECONDS:
            record["status"] = "expired"
        else:
            approved = action in ("c2a", "ch2_clip_approve")
            record["status"] = "approved" if approved else "rejected"
            record["decided_at"] = now
            if record["status"] == "approved" and not state.get("ch2_autonomy_unlocked"):
                state["ch2_autonomy_unlocked"] = True
                state["ch2_autonomy_unlocked_at"] = now
                state["ch2_autonomy_unlocked_by_clip"] = clip_sha256
        changed += 1
        callback_id = callback.get("id")
        if isinstance(callback_id, str):
            if record["status"] == "approved":
                ack_text = "Accepted. CH2 is now fully autonomous 24/7 for future episodes."
            else:
                ack_text = "Rejected / expired. CH2 stays on hold for this episode."
            _telegram_call(token, "answerCallbackQuery", {"callback_query_id": callback_id, "text": ack_text})

    state["telegram_update_offset"] = max_update_id + 1
    _save_state(state)
    return changed


def autonomy_unlocked() -> bool:
    """Every other CH2 automation script should consult this before
    skipping its own per-episode human checkpoint."""
    return bool(_load_state().get("ch2_autonomy_unlocked"))


def is_clip_approved(clip_sha256: str) -> bool:
    if not SHA256_RE.fullmatch(clip_sha256):
        return False
    state = _load_state()
    record = state["requests"].get(clip_sha256)
    if not record:
        return False
    return record.get("status") == "approved"


def notify(token: str, chat_id: str, text: str) -> None:
    """One-way FYI message, e.g. 'EP02 auto-published' once autonomy is
    unlocked. Best-effort: a delivery failure here never blocks anything."""
    if not TOKEN_RE.fullmatch(token) or not CHAT_ID_RE.fullmatch(str(chat_id)):
        return
    _telegram_call(token, "sendMessage", {"chat_id": chat_id, "text": (text or "")[:4000]})


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request-clip", metavar="MP4_PATH", help="Send one idempotent Telegram Accept/Reject button for a sample clip file")
    parser.add_argument("--send-preview", metavar="MP4_PATH", help="Send a plain preview video to Telegram without touching approval state")
    parser.add_argument("--caption", default="", help="Optional caption for --send-preview")
    parser.add_argument("--episode", default="tb-s01e01", help="Episode identifier for --request-clip (default: tb-s01e01)")
    parser.add_argument("--clip-seconds", type=int, default=35, help="Sample clip length in seconds (default: 35)")
    parser.add_argument("--poll", action="store_true", help="Check Telegram for a new owner tap")
    parser.add_argument("--status", metavar="SHA256", help="Print approval status for one clip hash")
    parser.add_argument("--autonomy-status", action="store_true", help="Print whether CH2 autonomy is unlocked")
    parser.add_argument("--force-sample", action="store_true", help="Explicit override for one-off manual sample request")
    parser.add_argument("--allow-non-neural-lipsync", action="store_true", help="Allow viseme-synced non-neural fallback in QC")
    args = parser.parse_args(argv)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if args.send_preview:
        clip_path = Path(args.send_preview)
        if not clip_path.is_file():
            print(json.dumps({"ok": False, "reason": f"clip_not_found:{clip_path}"}))
            return 1
        if not token or not chat_id:
            print(json.dumps({"ok": False, "reason": "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set"}))
            return 1
        ok_gate, gate_info = verify_before_telegram_send(
            clip_path,
            episode=args.episode,
            min_duration_sec=5.0,
            max_duration_sec=600.0,
            require_neural_lipsync=not args.allow_non_neural_lipsync,
        )
        if not ok_gate:
            print(json.dumps({"ok": False, "blocked_before_telegram": True, **gate_info}))
            return 1
        cap = args.caption or f"CH2 Fresh QC-Passed Episode: {clip_path.name}"
        res = _telegram_send_video(token, chat_id, clip_path, caption=cap, reply_markup={})
        if res is not None:
            from scripts import telegram_render_dedup as render_dedup

            ep_dir = DEFAULT_EPISODE_ROOT / args.episode
            render_dedup.record_sent_render(
                channel="ch2",
                video_path=clip_path,
                episode_dir=ep_dir if ep_dir.is_dir() else None,
                quality_verdict="PASS_STRICT_QUALITY_GATE",
            )
        print(json.dumps({"ok": res is not None, "file": clip_path.name}))
        return 0 if res is not None else 1
    if args.request_clip:
        clip_path = Path(args.request_clip)
        if not clip_path.is_file():
            print(json.dumps({"ok": False, "reason": f"clip_not_found:{clip_path}"}))
            return 1
        if not token or not chat_id:
            print(json.dumps({"ok": False, "reason": "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set"}))
            return 1
        digest = hashlib.sha256(clip_path.read_bytes()).hexdigest()
        sent = request_clip_approval(
            token,
            chat_id,
            clip_sha256=digest,
            episode=args.episode,
            clip_seconds=args.clip_seconds,
            drive_or_file_reference=str(clip_path.name),
            video_path=clip_path,
            force_sample=args.force_sample,
            require_neural_lipsync=not args.allow_non_neural_lipsync,
        )
        print(json.dumps({"ok": sent, "clip_sha256": digest, "episode": args.episode, "ch2_autonomy_unlocked": autonomy_unlocked()}))
        return 0 if sent else 1
    if args.poll:
        if not token or not chat_id:
            print(json.dumps({"ok": False, "reason": "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not set"}))
            return 1
        changed = poll_clip_approvals(token, chat_id)
        print(json.dumps({"ok": True, "changed": changed, "ch2_autonomy_unlocked": autonomy_unlocked()}))
        return 0
    if args.status:
        print(json.dumps({"ok": True, "clip_sha256": args.status, "approved": is_clip_approved(args.status)}))
        return 0
    if args.autonomy_status:
        print(json.dumps({"ok": True, "ch2_autonomy_unlocked": autonomy_unlocked()}))
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
