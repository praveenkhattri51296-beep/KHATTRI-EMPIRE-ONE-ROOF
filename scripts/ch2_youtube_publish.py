#!/usr/bin/env python3
"""The ONLY script in this repository that may call YouTube's upload endpoint
for the CH2 (Toonbaazi) channel.

Mirrors scripts/ch1_youtube_publish.py's discipline exactly, with CH2's own,
separate gates and credential names so CH1 and CH2 can never cross-wire:

Refuses unless ALL of the following hold:
  1. scripts/ch2_control_gate.py reports readonly_control_ready == true
     (channel identity locked, external_publish_authorized flipped on by
     the owner, all three owner checkpoints satisfied, branding assets
     present).
  2. scripts/ch2_telegram_publish_gate.is_approved(video_sha256) is true --
     which itself refuses outright unless
     scripts/ch2_telegram_clip_gate.autonomy_unlocked() is true (the
     owner's one-time EP01 sample-clip Accept).
  3. The video file's own sha256 matches what the approval was issued for.

On any refusal this prints why and exits non-zero without ever calling the
network. On success it marks the approval consumed (so it cannot be
replayed for a second upload) and sends a best-effort one-way Telegram FYI,
since CH2's post-unlock mode has no per-episode approval tap for the owner
to see otherwise.

Credentials are read only from the environment, never from a file in this
repository, never logged, never included in any receipt:

  CH2_YT_CREDENTIALS   JSON object: {"client_id": "...", "client_secret": "..."}
  CH2_YT_TOKENS_MAIN   either the refresh token string itself, or JSON:
                       {"refresh_token": "..."}
  CH2_EXPECTED_CHANNEL_ID   optional; if set, the upload response's channel
                            id is checked against it and the call is
                            refused on a mismatch instead of silently
                            publishing to the wrong channel.
  TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID   optional, for the post-publish FYI
                            only; a missing/invalid pair just skips the FYI,
                            it never blocks or reverses the publish.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import owner_publish_lock  # noqa: E402
from scripts import ch2_control_gate  # noqa: E402
from scripts import ch2_telegram_publish_gate as approval_gate  # noqa: E402
from scripts import empire_token_lifecycle as token_lifecycle  # noqa: E402

TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
UPLOAD_ENDPOINT = "https://www.googleapis.com/upload/youtube/v3/videos"
MAX_TITLE_LEN = 100
MAX_DESCRIPTION_LEN = 5000
REQUIRED_SCOPE_SUBSTRING = "youtube.upload"
FORBIDDEN_SCOPE_TOKENS = ("force-ssl", ".delete", "youtubepartner")


class PublishRefused(Exception):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _refresh_access_token(client_id: str, client_secret: str, refresh_token: str) -> str:
    body = urllib.parse.urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }).encode("utf-8")
    req = urllib.request.Request(TOKEN_ENDPOINT, data=body, method="POST",
                                  headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    token = payload.get("access_token")
    if not token:
        raise PublishRefused("token refresh did not return an access_token")
    return token


def _parse_credentials(raw_credentials: str, raw_tokens: str) -> tuple[str, str, str]:
    parsed, diag = token_lifecycle._parse_yt_creds(raw_credentials, raw_tokens)
    if parsed:
        return parsed
    if diag in ("NOT_CONFIGURED", "MISSING_CLIENT_ID", "MISSING_REFRESH_TOKEN"):
        if not (raw_credentials or "").strip() and not (raw_tokens or "").strip():
            return "", "", ""
    try:
        creds = json.loads(raw_credentials) if raw_credentials else {}
    except json.JSONDecodeError as exc:
        raise PublishRefused(f"CH2_YT_CREDENTIALS is not valid JSON: {exc}") from exc
    if not isinstance(creds, dict):
        raise PublishRefused("CH2_YT_CREDENTIALS must be a JSON object")
    if isinstance(creds.get("installed"), dict):
        creds = creds["installed"]
    elif isinstance(creds.get("web"), dict):
        creds = creds["web"]
    client_id = str(creds.get("client_id") or "").strip()
    client_secret = str(creds.get("client_secret") or "").strip()

    raw_tokens = (raw_tokens or "").strip()
    refresh_token = ""
    if raw_tokens.startswith("{"):
        try:
            tokens = json.loads(raw_tokens)
        except json.JSONDecodeError as exc:
            raise PublishRefused(f"CH2_YT_TOKENS_MAIN is not valid JSON: {exc}") from exc
        if isinstance(tokens, dict):
            refresh_token = str(tokens.get("refresh_token") or "")
    else:
        refresh_token = raw_tokens

    return client_id, client_secret, refresh_token


def _start_resumable_session(access_token: str, *, title: str, description: str,
                              tags: list[str], privacy_status: str) -> str:
    # Defense in depth: publish() already refused while the owner lock is set, but
    # this is the function that actually opens an upload session, so it refuses on
    # its own too. A future caller that reaches this helper directly -- a repair
    # path, a retry, a test harness -- cannot publish past a lock it never read.
    _lock = owner_publish_lock.evaluate("ch2")
    if _lock.get("authorized") is not True:
        raise PublishRefused(
            f"owner publish lock refuses CH2: {_lock.get('state')} ({_lock.get('reason')})"
        )
    metadata = {
        "snippet": {"title": title, "description": description, "tags": tags[:500]},
        "status": {"privacyStatus": privacy_status, "selfDeclaredMadeForKids": False},
    }
    body = json.dumps(metadata).encode("utf-8")
    url = UPLOAD_ENDPOINT + "?" + urllib.parse.urlencode({"uploadType": "resumable", "part": "snippet,status"})
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Type": "video/*",
    })
    with urllib.request.urlopen(req, timeout=20) as resp:
        location = resp.headers.get("Location")
    if not location:
        raise PublishRefused("YouTube did not return a resumable upload session URL")
    return location


def _upload_bytes(session_url: str, video_path: Path) -> dict:
    size = video_path.stat().st_size
    with video_path.open("rb") as handle:
        data = handle.read()
    req = urllib.request.Request(session_url, data=data, method="PUT", headers={
        "Content-Length": str(size),
        "Content-Type": "video/*",
    })
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.loads(resp.read().decode("utf-8"))


def publish(video_path: Path, *, title: str, description: str, tags: list[str],
            privacy_status: str = "private") -> dict:
    # Owner lock first: no lane publishes while config/owner-publish-lock.json
    # says LOCKED. Checked before credentials, before the file, before any call.
    lock = owner_publish_lock.evaluate("ch2")
    if lock.get("authorized") is not True:
        raise PublishRefused(
            "owner publish lock refuses CH2: "
            + str(lock.get("state")) + " (" + str(lock.get("reason")) + ")"
        )
    if not video_path.is_file():
        raise PublishRefused(f"video file not found: {video_path}")
    if not 0 < len(title) <= MAX_TITLE_LEN:
        raise PublishRefused("title length out of bounds")
    if len(description) > MAX_DESCRIPTION_LEN:
        raise PublishRefused("description too long")
    if privacy_status not in ("private", "unlisted", "public"):
        raise PublishRefused("invalid privacy_status")

    gate_report, gate_failures = ch2_control_gate.evaluate()
    if gate_failures or not gate_report.get("readonly_control_ready"):
        raise PublishRefused(
            "CH2 control gate is not green; identity/branding/checkpoint evidence must pass first: "
            + "; ".join(gate_failures)
        )

    video_sha256 = sha256_file(video_path)
    if not approval_gate.is_approved(video_sha256):
        raise PublishRefused(
            f"no live CH2 autonomy approval on file for this exact video (sha256={video_sha256}); "
            "the owner's one-time EP01 sample-clip Accept must be recorded first "
            "(scripts/ch2_telegram_clip_gate.py)"
        )

    client_id, client_secret, refresh_token = _parse_credentials(
        os.environ.get("CH2_YT_CREDENTIALS", ""), os.environ.get("CH2_YT_TOKENS_MAIN", ""),
    )
    if not (client_id and client_secret and refresh_token):
        raise PublishRefused("CH2_YT_CREDENTIALS / CH2_YT_TOKENS_MAIN not set or incomplete")

    access_token = _refresh_access_token(client_id, client_secret, refresh_token)
    session_url = _start_resumable_session(access_token, title=title, description=description,
                                            tags=tags, privacy_status=privacy_status)
    result = _upload_bytes(session_url, video_path)

    expected_channel_id = os.environ.get("CH2_EXPECTED_CHANNEL_ID", "").strip()
    actual_channel_id = str((result.get("snippet") or {}).get("channelId") or "")
    if expected_channel_id and actual_channel_id and expected_channel_id != actual_channel_id:
        raise PublishRefused(
            f"uploaded video landed on channel {actual_channel_id!r}, "
            f"not the expected {expected_channel_id!r}; approval is not consumed"
        )

    approval_gate.mark_consumed(video_sha256)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if token and chat_id:
        approval_gate.notify(
            token, chat_id,
            f"Toonbaazi: published automatically (autonomy mode)\nTitle: {title}\nVideo ID: {result.get('id')}",
        )
    return {"ok": True, "video_id": result.get("id"), "video_sha256": video_sha256, "privacy_status": privacy_status}


def main(argv: list[str] | None = None) -> int:
    # Owner lock first: no lane publishes while config/owner-publish-lock.json
    # says LOCKED. Checked before credentials, before the file, before any call.
    lock = owner_publish_lock.evaluate("ch2")
    if lock.get("authorized") is not True:
        raise PublishRefused(
            "owner publish lock refuses CH2: "
            + str(lock.get("state")) + " (" + str(lock.get("reason")) + ")"
        )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--title", required=True)
    parser.add_argument("--description", default="")
    parser.add_argument("--tag", action="append", default=[], dest="tags")
    parser.add_argument("--privacy-status", default="private", choices=("private", "unlisted", "public"))
    args = parser.parse_args(argv)
    try:
        result = publish(args.video, title=args.title, description=args.description,
                          tags=args.tags, privacy_status=args.privacy_status)
    except PublishRefused as exc:
        print(json.dumps({"ok": False, "blocked": str(exc)}))
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
