#!/usr/bin/env python3
"""Owner-gated, single-video YouTube unlisting for two pre-approved IDs.

Default invocation is a local dry-run plan: it performs no network calls.
`--execute` requires (1) the exact authorized channel/video pair, (2) a live
YouTube Data API credential, and (3) a one-time Telegram callback bound to a
SHA-256 digest of the action. The code only uses channels.list,
videos.list, and videos.update; it has no upload or delete operation.

Execution requires a dedicated Telegram bot/chat (UNLIST_TELEGRAM_BOT_TOKEN,
UNLIST_TELEGRAM_CHAT_ID) so the existing CH1 publish-approval poller cannot
consume or acknowledge unlist callbacks. The private Telegram chat ID also
pins the callback sender. YouTube credentials are read only from
UNLIST_YT_CREDENTIALS and UNLIST_YT_TOKENS; secrets are never printed or saved.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

CHANNEL_HANDLE = "@unfortunatelyhuman_"
TARGET_VIDEO_IDS = frozenset({"UwPbacH_t4g", "F0A3hMI4J60"})
VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}\Z")
CHANNEL_ID_RE = re.compile(r"UC[A-Za-z0-9_-]{22}\Z")
TELEGRAM_TOKEN_RE = re.compile(r"[0-9]{1,20}:[A-Za-z0-9_-]{1,200}\Z")
MAX_RESPONSE_BYTES = 256 * 1024
MAX_TIMEOUT_SECONDS = 600
YOUTUBE_API = "https://www.googleapis.com/youtube/v3/"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
TELEGRAM_API = "https://api.telegram.org/bot"
YOUTUBE_WRITE_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"


class UnlistRefused(ValueError):
    """A fail-closed refusal with a safe, non-secret reason code."""


@dataclass(frozen=True)
class VideoSnapshot:
    video_id: str
    channel_id: str
    title: str
    privacy_status: str
    etag: str
    status: dict[str, Any]


def dry_run_plan(video_id: str) -> dict[str, Any]:
    if video_id not in TARGET_VIDEO_IDS or VIDEO_ID_RE.fullmatch(video_id) is None:
        raise UnlistRefused("video_not_allowlisted")
    return {
        "schema": "YOUTUBE_UNLIST_DRY_RUN_V1",
        "mode": "DRY_RUN",
        "channel_handle": CHANNEL_HANDLE,
        "video_id": video_id,
        "transition": "public -> unlisted",
        "required_confirm_phrase": expected_confirm_phrase(video_id),
        "telegram_sha256_owner_tap_required": True,
        "network_calls": 0,
        "writes": False,
    }


def expected_confirm_phrase(video_id: str) -> str:
    """The exact human confirm phrase that must accompany --execute."""
    if video_id not in TARGET_VIDEO_IDS or VIDEO_ID_RE.fullmatch(video_id) is None:
        raise UnlistRefused("video_not_allowlisted")
    return "UNLIST-CONFIRM-" + video_id


def _request_digest(video_id: str, channel_id: str, title: str, etag: str) -> str:
    request = {
        "schema": "YOUTUBE_UNLIST_APPROVAL_V1",
        "action": "videos.update:privacyStatus=unlisted",
        "channel_handle": CHANNEL_HANDLE,
        "channel_id": channel_id,
        "video_id": video_id,
        "title": title,
        "etag": etag,
        "from": "public",
        "to": "unlisted",
    }
    raw = json.dumps(request, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def _callback_code(digest: str) -> str:
    if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise UnlistRefused("invalid_approval_digest")
    raw = bytes.fromhex(digest)
    return "unlist:" + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, _req, _fp, _code, _msg, _headers, _newurl):
        return None


def _open_json(request: urllib.request.Request, *, max_bytes: int = MAX_RESPONSE_BYTES) -> dict[str, Any]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=20) as response:
            if not 200 <= response.status < 300 or response.geturl() != request.full_url:
                raise UnlistRefused("api_request_rejected")
            raw = response.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        # Do not include the URL, request headers, response body, or credentials.
        raise UnlistRefused(f"api_http_{exc.code}") from None
    except (OSError, urllib.error.URLError, TimeoutError):
        raise UnlistRefused("api_unavailable") from None
    if len(raw) > max_bytes:
        raise UnlistRefused("api_response_too_large")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        raise UnlistRefused("api_response_invalid") from None
    if type(doc) is not dict:
        raise UnlistRefused("api_response_invalid")
    return doc


def _refresh_access_token(raw_credentials: str, raw_tokens: str) -> str:
    try:
        credentials = json.loads(raw_credentials)
        tokens = json.loads(raw_tokens) if raw_tokens.lstrip().startswith("{") else {"refresh_token": raw_tokens}
    except (json.JSONDecodeError, TypeError):
        raise UnlistRefused("youtube_credentials_invalid") from None
    if type(credentials) is not dict or type(tokens) is not dict:
        raise UnlistRefused("youtube_credentials_invalid")
    client_id = credentials.get("client_id")
    client_secret = credentials.get("client_secret")
    refresh_token = tokens.get("refresh_token")
    if not all(isinstance(value, str) and value.strip() for value in (client_id, client_secret, refresh_token)):
        raise UnlistRefused("youtube_credentials_missing")
    form = urllib.parse.urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }).encode("utf-8")
    request = urllib.request.Request(TOKEN_ENDPOINT, data=form, method="POST", headers={
        "Content-Type": "application/x-www-form-urlencoded",
    })
    result = _open_json(request)
    access_token = result.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise UnlistRefused("youtube_token_refresh_failed")
    granted = result.get("scope")
    if isinstance(granted, str) and granted.strip():
        scopes = set(granted.split())
        if YOUTUBE_WRITE_SCOPE not in scopes or any("youtube.delete" in scope or "youtubepartner" in scope for scope in scopes):
            raise UnlistRefused("youtube_scope_not_permitted")
    return access_token


class YouTubeDataApi:
    """Minimal YouTube API client; intentionally exposes no upload/delete calls."""

    def __init__(self, access_token: str):
        if not isinstance(access_token, str) or not access_token:
            raise UnlistRefused("youtube_access_token_missing")
        self.__access_token = access_token

    def _call(self, method: str, resource: str, params: dict[str, str], body: dict | None = None,
              *, etag: str | None = None) -> dict[str, Any]:
        if resource not in {"channels", "videos"} or method not in {"GET", "PUT"}:
            raise UnlistRefused("api_operation_not_allowed")
        query = urllib.parse.urlencode(params)
        url = YOUTUBE_API + resource + "?" + query
        headers = {"Authorization": "Bearer " + self.__access_token, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        if etag:
            headers["If-Match"] = etag
        return _open_json(urllib.request.Request(url, data=data, method=method, headers=headers))

    def channel_id_for_handle(self) -> str:
        handle = CHANNEL_HANDLE.removeprefix("@").strip()
        response = self._call("GET", "channels", {"part": "id", "forHandle": handle})
        items = response.get("items")
        if type(items) is not list or len(items) != 1 or type(items[0]) is not dict:
            raise UnlistRefused("channel_handle_not_resolved")
        channel_id = items[0].get("id")
        if not isinstance(channel_id, str) or not CHANNEL_ID_RE.fullmatch(channel_id):
            raise UnlistRefused("channel_id_invalid")
        mine = self._call("GET", "channels", {"part": "id", "mine": "true", "maxResults": "50"})
        authorized = mine.get("items")
        if type(authorized) is not list or any(type(row) is not dict for row in authorized):
            raise UnlistRefused("authenticated_channel_unavailable")
        if not any(row.get("id") == channel_id for row in authorized):
            raise UnlistRefused("authenticated_channel_mismatch")
        return channel_id

    def get_video(self, video_id: str) -> VideoSnapshot:
        if video_id not in TARGET_VIDEO_IDS or VIDEO_ID_RE.fullmatch(video_id) is None:
            raise UnlistRefused("video_not_allowlisted")
        response = self._call("GET", "videos", {"part": "snippet,status", "id": video_id})
        items = response.get("items")
        if type(items) is not list or len(items) != 1 or type(items[0]) is not dict:
            raise UnlistRefused("video_not_found_or_ambiguous")
        item = items[0]
        snippet, status = item.get("snippet"), item.get("status")
        if (item.get("id") != video_id or type(snippet) is not dict or type(status) is not dict
                or not isinstance(snippet.get("channelId"), str)
                or not isinstance(snippet.get("title"), str)
                or status.get("privacyStatus") not in {"public", "unlisted", "private"}
                or not isinstance(item.get("etag"), str) or not item["etag"]):
            raise UnlistRefused("video_metadata_invalid")
        return VideoSnapshot(video_id, snippet["channelId"], snippet["title"],
                             status["privacyStatus"], item["etag"], dict(status))

    def update_unlisted(self, snapshot: VideoSnapshot) -> None:
        if snapshot.video_id not in TARGET_VIDEO_IDS or snapshot.privacy_status != "public":
            raise UnlistRefused("video_state_not_public")
        status = dict(snapshot.status)
        status["privacyStatus"] = "unlisted"
        self._call("PUT", "videos", {"part": "status"},
                   {"id": snapshot.video_id, "status": status}, etag=snapshot.etag)


def _telegram_callback_action(update: object, owner_chat_id: int, message_id: int,
                              approval_code: str) -> str | None:
    if type(update) is not dict:
        return None
    callback = update.get("callback_query")
    if type(callback) is not dict:
        return None
    sender = callback.get("from")
    message = callback.get("message")
    chat = message.get("chat") if type(message) is dict else None
    expected_reject = "reject:" + approval_code.removeprefix("unlist:")
    if (type(sender) is not dict or type(chat) is not dict
            or sender.get("id") != owner_chat_id or chat.get("id") != owner_chat_id
            or message.get("message_id") != message_id):
        return None
    if callback.get("data") == approval_code:
        return "approve"
    if callback.get("data") == expected_reject:
        return "reject"
    return None


class TelegramOwnerApproval:
    """Dedicated-bot one-tap approval bound to one exact SHA-256 request."""

    def __init__(self, token: str, chat_id: str):
        if not isinstance(token, str) or not TELEGRAM_TOKEN_RE.fullmatch(token):
            raise UnlistRefused("telegram_credentials_missing")
        if not isinstance(chat_id, str) or not chat_id.isdecimal() or int(chat_id) <= 0:
            raise UnlistRefused("telegram_private_owner_chat_required")
        self.__token = token
        self.__chat_id = int(chat_id)

    def _telegram(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = TELEGRAM_API + self.__token + "/" + method
        request = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST",
                                         headers={"Content-Type": "application/json"})
        result = _open_json(request)
        if result.get("ok") is not True:
            raise UnlistRefused("telegram_request_rejected")
        return result

    def approve(self, snapshot: VideoSnapshot, channel_id: str, digest: str, *, timeout: int) -> bool:
        code = _callback_code(digest)
        text = (
            "OWNER APPROVAL REQUIRED — YouTube unlist\n"
            f"Channel: {CHANNEL_HANDLE} ({channel_id})\n"
            f"Video: {snapshot.title}\n"
            f"Video ID: {snapshot.video_id}\n"
            "Requested change: public → unlisted (no delete)\n"
            f"Request SHA-256: {digest}\n"
            "Approve only this exact video and transition."
        )
        sent = self._telegram("sendMessage", {
            "chat_id": self.__chat_id,
            "text": text,
            "reply_markup": {"inline_keyboard": [[
                {"text": "Approve this unlist", "callback_data": code},
                {"text": "Reject", "callback_data": "reject:" + code.removeprefix("unlist:")},
            ]]},
        })
        message = sent.get("result")
        if type(message) is not dict or type(message.get("message_id")) is not int:
            raise UnlistRefused("telegram_message_unavailable")
        message_id = message["message_id"]
        deadline = time.monotonic() + timeout
        offset = 0
        while time.monotonic() < deadline:
            updates_doc = self._telegram("getUpdates", {
                "offset": offset,
                "timeout": 0,
                "limit": 100,
                "allowed_updates": ["callback_query"],
            })
            updates = updates_doc.get("result")
            if type(updates) is not list:
                raise UnlistRefused("telegram_updates_invalid")
            for update in updates:
                if type(update) is not dict or type(update.get("update_id")) is not int:
                    continue
                offset = max(offset, update["update_id"] + 1)
                action = _telegram_callback_action(update, self.__chat_id, message_id, code)
                if action is None:
                    continue
                callback_id = update["callback_query"].get("id")
                if isinstance(callback_id, str):
                    try:
                        self._telegram("answerCallbackQuery", {"callback_query_id": callback_id})
                    except UnlistRefused:
                        pass
                return action == "approve"
            time.sleep(min(2.0, max(0.0, deadline - time.monotonic())))
        return False


def execute_unlist(video_id: str, api: Any, approval: Any, *, expected_channel_id: str,
                   timeout: int = 300, confirm_phrase: str | None = None) -> dict[str, Any]:
    if video_id not in TARGET_VIDEO_IDS or VIDEO_ID_RE.fullmatch(video_id) is None:
        raise UnlistRefused("video_not_allowlisted")
    # Phrase gate first: a wrong/absent phrase aborts before any network call,
    # before any owner ping, and before any write.
    if not isinstance(confirm_phrase, str) or confirm_phrase != expected_confirm_phrase(video_id):
        raise UnlistRefused("confirm_phrase_mismatch")
    if not isinstance(expected_channel_id, str) or not CHANNEL_ID_RE.fullmatch(expected_channel_id):
        raise UnlistRefused("expected_channel_id_invalid")
    if type(timeout) is not int or not 1 <= timeout <= MAX_TIMEOUT_SECONDS:
        raise UnlistRefused("approval_timeout_invalid")
    handle_channel = api.channel_id_for_handle()
    if handle_channel != expected_channel_id:
        raise UnlistRefused("authenticated_channel_mismatch")
    snapshot = api.get_video(video_id)
    if snapshot.channel_id != expected_channel_id:
        raise UnlistRefused("video_owned_by_different_channel")
    if snapshot.privacy_status == "unlisted":
        return {"ok": True, "status": "already_unlisted", "video_id": video_id,
                "channel_id": expected_channel_id,
                "privacy_before": "unlisted", "privacy_after": "unlisted", "writes": 0}
    if snapshot.privacy_status != "public":
        raise UnlistRefused("video_not_public")
    digest = _request_digest(video_id, expected_channel_id, snapshot.title, snapshot.etag)
    if not approval.approve(snapshot, expected_channel_id, digest, timeout=timeout):
        return {"ok": False, "status": "owner_approval_not_received", "video_id": video_id,
                "request_sha256": digest, "privacy_before": snapshot.privacy_status,
                "privacy_after": snapshot.privacy_status, "writes": 0}
    current = api.get_video(video_id)
    if (current.channel_id != snapshot.channel_id or current.privacy_status != snapshot.privacy_status
            or current.etag != snapshot.etag or current.title != snapshot.title):
        raise UnlistRefused("video_changed_after_approval")
    api.update_unlisted(current)
    result = api.get_video(video_id)
    if result.channel_id != expected_channel_id or result.privacy_status != "unlisted":
        raise UnlistRefused("unlist_readback_failed")
    return {"ok": True, "status": "unlisted", "video_id": video_id,
            "channel_id": expected_channel_id, "channel_handle": CHANNEL_HANDLE,
            "privacy_before": "public", "privacy_after": "unlisted",
            "request_sha256": digest, "writes": 1}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail-closed YouTube unlist executor")
    parser.add_argument("video_id", choices=sorted(TARGET_VIDEO_IDS))
    parser.add_argument("--confirm", default="",
                        help="exact phrase UNLIST-CONFIRM-<videoId>; required with --execute")
    parser.add_argument("--execute", action="store_true",
                        help="request a SHA-bound Telegram owner tap, then unlist this one video")
    parser.add_argument("--approval-timeout", type=int, default=300)
    args = parser.parse_args(argv)
    if not args.execute:
        print(json.dumps(dry_run_plan(args.video_id), sort_keys=True))
        return 0
    try:
        if not 1 <= args.approval_timeout <= MAX_TIMEOUT_SECONDS:
            raise UnlistRefused("approval_timeout_invalid")
        # Phrase gate before any environment read, credential refresh or
        # network call, so a wrong/absent phrase cannot reach the provider.
        if args.confirm != expected_confirm_phrase(args.video_id):
            raise UnlistRefused("confirm_phrase_mismatch")
        expected_channel_id = os.environ.get("EXPECTED_CHANNEL_ID", "")
        access_token = _refresh_access_token(
            os.environ.get("UNLIST_YT_CREDENTIALS", ""), os.environ.get("UNLIST_YT_TOKENS", ""),
        )
        api = YouTubeDataApi(access_token)
        approval = TelegramOwnerApproval(
            os.environ.get("UNLIST_TELEGRAM_BOT_TOKEN", ""),
            os.environ.get("UNLIST_TELEGRAM_CHAT_ID", ""),
        )
        result = execute_unlist(args.video_id, api, approval,
                                expected_channel_id=expected_channel_id,
                                timeout=args.approval_timeout,
                                confirm_phrase=args.confirm)
    except UnlistRefused as exc:
        print(json.dumps({"ok": False, "reason": str(exc)}, sort_keys=True), file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0 if result.get("ok") else 3


if __name__ == "__main__":
    raise SystemExit(main())
