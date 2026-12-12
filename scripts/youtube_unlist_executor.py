#!/usr/bin/env python3
"""Fail-closed, single-video YouTube unlisting for the two authorized IDs.

The default invocation is a network-free dry-run. A live execution requires
an exact per-video workflow confirmation phrase, the pinned CH1 channel, a
public video owned by that channel, an ETag-stable videos.update, and an
independent API read-back. This module exposes no upload or delete operation.
Credentials are read only from the existing YT_CREDENTIALS, YT_TOKENS_MAIN,
and EXPECTED_CHANNEL_ID environment variables; none are logged or persisted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CHANNEL_HANDLE = "@unfortunatelyhuman_"
TARGET_VIDEO_IDS = frozenset({"UwPbacH_t4g", "F0A3hMI4J60"})
VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}\Z")
CHANNEL_ID_RE = re.compile(r"UC[A-Za-z0-9_-]{22}\Z")
RUN_ID_RE = re.compile(r"[0-9]{1,20}\Z")
MAX_RESPONSE_BYTES = 256 * 1024
MAX_RECEIPT_BYTES = 64 * 1024
YOUTUBE_API = "https://www.googleapis.com/youtube/v3/"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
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


def confirmation_phrase(video_id: str) -> str:
    if video_id not in TARGET_VIDEO_IDS or VIDEO_ID_RE.fullmatch(video_id) is None:
        raise UnlistRefused("video_not_allowlisted")
    return f"UNLIST-CONFIRM-{video_id}"


def validate_confirmation_phrase(video_id: str, phrase: str) -> None:
    expected = confirmation_phrase(video_id)
    if not isinstance(phrase, str) or phrase != expected:
        raise UnlistRefused("confirmation_phrase_mismatch")


def dry_run_plan(video_id: str) -> dict[str, Any]:
    confirmation_phrase(video_id)
    return {
        "schema": "YOUTUBE_UNLIST_DRY_RUN_V2",
        "mode": "DRY_RUN",
        "channel_handle": CHANNEL_HANDLE,
        "video_id": video_id,
        "transition": "public -> unlisted",
        "confirmation_phrase_required": True,
        "required_confirmation_phrase": confirmation_phrase(video_id),
        "network_calls": 0,
        "writes": False,
    }


def _request_digest(video_id: str, channel_id: str, title: str, etag: str) -> str:
    request = {
        "schema": "YOUTUBE_UNLIST_APPROVAL_V2",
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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, _req, _fp, _code, _msg, _headers, _newurl):
        return None


def _refusal_from_http_error(exc: urllib.error.HTTPError) -> str:
    """Carry YouTube's own reason identifier into the refusal string.

    A bare api_http_403 cannot say WHY the request was refused; YouTube's
    camelCase reason (quotaExceeded, uploadLimitExceeded, ...) names the
    fix. Fall back to the status code whenever the body is unreadable,
    unstructured, or the reason is not a plain identifier.
    """
    try:
        raw = exc.read(65536)
    except Exception:  # noqa: BLE001
        raw = b""
    reason = ""
    try:
        doc = json.loads(raw.decode("utf-8", errors="replace"))
    except (UnicodeError, json.JSONDecodeError, TypeError):
        doc = None
    if isinstance(doc, dict):
        err = doc.get("error")
        if isinstance(err, dict):
            entries = err.get("errors")
            if isinstance(entries, list):
                for entry in entries:
                    if isinstance(entry, dict):
                        candidate = entry.get("reason")
                        if isinstance(candidate, str) and candidate.strip():
                            reason = candidate.strip()
                            break
    if reason and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", reason):
        return f"api_http_{exc.code}_{reason}"
    return f"api_http_{exc.code}"


def _open_json(request: urllib.request.Request, *, max_bytes: int = MAX_RESPONSE_BYTES) -> dict[str, Any]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=20) as response:
            if not 200 <= response.status < 300 or response.geturl() != request.full_url:
                raise UnlistRefused("api_request_rejected")
            raw = response.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        raise UnlistRefused(_refusal_from_http_error(exc)) from None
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
            # Report the granted scope NAMES only (never a token), so the
            # lane doctor can say which authority is missing instead of a
            # bare "not permitted" that nobody can act on. Google's own scope
            # strings are public identifiers, not secrets.
            public = sorted(
                s for s in scopes
                if s.startswith("https://www.googleapis.com/auth/")
                or s.startswith("https://www.googleapis.com/auth/youtube")
            )
            raise UnlistRefused("youtube_scope_not_permitted:%s" % ",".join(public))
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


def execute_unlist(video_id: str, api: Any, *, expected_channel_id: str,
                   confirm_phrase: str) -> dict[str, Any]:
    """Execute one exact phrase-authorized transition and independently read it back."""
    validate_confirmation_phrase(video_id, confirm_phrase)
    if not isinstance(expected_channel_id, str) or not CHANNEL_ID_RE.fullmatch(expected_channel_id):
        raise UnlistRefused("expected_channel_id_invalid")
    handle_channel = api.channel_id_for_handle()
    if handle_channel != expected_channel_id:
        raise UnlistRefused("authenticated_channel_mismatch")
    snapshot = api.get_video(video_id)
    if snapshot.channel_id != expected_channel_id:
        raise UnlistRefused("video_owned_by_different_channel")
    if snapshot.privacy_status == "unlisted":
        return {"ok": True, "status": "already_unlisted", "video_id": video_id,
                "channel_id": expected_channel_id, "privacy_before": "unlisted",
                "privacy_after": "unlisted", "writes": 0,
                "request_sha256": _request_digest(video_id, expected_channel_id, snapshot.title, snapshot.etag)}
    if snapshot.privacy_status != "public":
        raise UnlistRefused("video_not_public")
    digest = _request_digest(video_id, expected_channel_id, snapshot.title, snapshot.etag)
    current = api.get_video(video_id)
    if (current.channel_id != snapshot.channel_id or current.privacy_status != snapshot.privacy_status
            or current.etag != snapshot.etag or current.title != snapshot.title):
        raise UnlistRefused("video_changed_before_update")
    api.update_unlisted(current)
    result = api.get_video(video_id)
    if result.channel_id != expected_channel_id or result.privacy_status != "unlisted":
        raise UnlistRefused("unlist_readback_failed")
    return {"ok": True, "status": "unlisted", "video_id": video_id,
            "channel_id": expected_channel_id, "channel_handle": CHANNEL_HANDLE,
            "privacy_before": "public", "privacy_after": "unlisted",
            "request_sha256": digest, "writes": 1}


def write_receipt(video_id: str, run_id: str, result: dict[str, Any], *, root: Path = ROOT) -> Path:
    if video_id not in TARGET_VIDEO_IDS or not RUN_ID_RE.fullmatch(str(run_id)):
        raise UnlistRefused("receipt_identity_invalid")
    if (not isinstance(result, dict) or result.get("ok") is not True
            or result.get("video_id") != video_id
            or result.get("privacy_after") != "unlisted"):
        raise UnlistRefused("receipt_not_proven")
    path = Path(root) / "state" / "youtube-unlist-receipts" / f"{video_id}-{run_id}.json"
    root_path = Path(root).resolve()
    cursor = root_path
    for part in path.relative_to(root_path).parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise UnlistRefused("receipt_path_unsafe")
    resolved = path.resolve()
    try:
        resolved.relative_to(root_path)
    except ValueError:
        raise UnlistRefused("receipt_path_unsafe") from None
    receipt = {
        "schema": "YOUTUBE_UNLIST_RECEIPT_V1",
        "run_id": str(run_id),
        "executed_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        **result,
    }
    raw = (json.dumps(receipt, sort_keys=True, indent=2) + "\n").encode("utf-8")
    if len(raw) > MAX_RECEIPT_BYTES:
        raise UnlistRefused("receipt_too_large")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(raw)
    try:
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    tmp.replace(path)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail-closed YouTube unlist executor")
    parser.add_argument("video_id", choices=sorted(TARGET_VIDEO_IDS))
    parser.add_argument("--confirm-phrase", default="",
                        help="must exactly equal UNLIST-CONFIRM-<videoId>")
    parser.add_argument("--run-id", default="", help="numeric workflow run ID used to name the receipt")
    args = parser.parse_args(argv)
    if not args.confirm_phrase:
        print(json.dumps(dry_run_plan(args.video_id), sort_keys=True))
        return 0
    try:
        # Reject malformed approvals before reading credentials or making network calls.
        validate_confirmation_phrase(args.video_id, args.confirm_phrase)
        if not RUN_ID_RE.fullmatch(str(args.run_id)):
            raise UnlistRefused("receipt_identity_invalid")
        expected_channel_id = os.environ.get("EXPECTED_CHANNEL_ID", "")
        # Existing CH1 secret names only; dedicated UNLIST_* aliases still work.
        access_token = _refresh_access_token(
            os.environ.get("YT_CREDENTIALS") or os.environ.get("UNLIST_YT_CREDENTIALS", ""),
            os.environ.get("YT_TOKENS_MAIN") or os.environ.get("UNLIST_YT_TOKENS", ""),
        )
        api = YouTubeDataApi(access_token)
        result = execute_unlist(args.video_id, api, expected_channel_id=expected_channel_id,
                                confirm_phrase=args.confirm_phrase)
        receipt_path = write_receipt(args.video_id, args.run_id, result)
    except UnlistRefused as exc:
        print(json.dumps({"ok": False, "reason": str(exc)}, sort_keys=True), file=sys.stderr)
        return 2
    result = {**result, "receipt_path": str(receipt_path.relative_to(ROOT))}
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
