#!/usr/bin/env python3
"""Portable one-time CH1 read-only verifier: stdlib, PKCE, no token persistence."""
import argparse
import base64
import hashlib
import http.server
import json
import re
import secrets
import sys
import time
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Optional, Tuple

SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
EXPECTED_HANDLE = "@unfortunatelyhuman_"
BUILD_ID = "ch1-portable-v10-stdlib-pkce-ephemeral-token"
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
CHANNELS = "https://www.googleapis.com/youtube/v3/channels"
OFFICIAL_AUTH_URIS = {
    "https://accounts.google.com/o/oauth2/auth",
    "https://accounts.google.com/o/oauth2/v2/auth",
}
CHANNEL_ID_PATTERN = re.compile(r"UC[A-Za-z0-9_-]{22}")
CALLBACK_SECONDS = 180
MAX_CONFIG_BYTES = 256 * 1024
MAX_RESPONSE_BYTES = 1024 * 1024
MINIMUM_PYTHON = (3, 11)
MANIFEST_NAME = "PACKAGE-CONTENTS-SHA256.json"
PACKAGE_FILES = {
    "APPROVE-READONLY.cmd",
    "README.md",
    "RUN-READONLY.cmd",
    "START-HERE.cmd",
    "verifier.py",
}


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """API redirects are unexpected and must not receive OAuth credentials."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


API_OPENER = urllib.request.build_opener(NoRedirectHandler())


def read_limited(response) -> bytes:
    payload = response.read(MAX_RESPONSE_BYTES + 1)
    if len(payload) > MAX_RESPONSE_BYTES:
        raise ValueError("official API response exceeded the safe size limit")
    return payload


def parse_official_response_time(value: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError("official API response time is missing")
    try:
        observed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("official API response time is invalid") from exc
    if observed.tzinfo is None:
        raise ValueError("official API response time lacks a timezone")
    return observed.astimezone(timezone.utc)


def verify_package_integrity() -> None:
    root = Path(__file__).resolve().parent
    manifest_path = root / MANIFEST_NAME
    if not manifest_path.is_file():
        raise ValueError("package integrity manifest missing; extract the complete ZIP")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = manifest.get("files")
    if manifest.get("schema") != 1 or manifest.get("algorithm") != "sha256":
        raise ValueError("package integrity manifest format invalid")
    if not isinstance(files, dict) or set(files) != PACKAGE_FILES:
        raise ValueError("package integrity manifest file set invalid")
    for name in sorted(PACKAGE_FILES):
        candidate = root / name
        if not candidate.is_file():
            raise ValueError("package file missing: " + name)
        actual = hashlib.sha256(candidate.read_bytes()).hexdigest()
        expected = files.get(name)
        if not isinstance(expected, str) or not secrets.compare_digest(actual, expected):
            raise ValueError("package integrity check failed: " + name)


def post(url: str, data: dict) -> dict:
    request = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(data).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with API_OPENER.open(request, timeout=30) as response:
        return json.loads(read_limited(response))


def revoke(token: str) -> bool:
    request = urllib.request.Request(
        REVOKE,
        data=urllib.parse.urlencode({"token": token}).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with API_OPENER.open(request, timeout=30) as response:
        read_limited(response)
        return 200 <= response.status < 300


def load_installed_config(config_path: Path) -> Tuple[str, Optional[str]]:
    if not config_path.is_file():
        raise ValueError("selected OAuth client JSON is not a file")
    if config_path.stat().st_size > MAX_CONFIG_BYTES:
        raise ValueError("selected OAuth client JSON is unexpectedly large")
    document = json.loads(config_path.read_text(encoding="utf-8"))
    if "web" in document or not isinstance(document.get("installed"), dict):
        raise ValueError("an installed-app OAuth client JSON is required")
    config = document["installed"]
    client_id = config.get("client_id")
    if not isinstance(client_id, str) or not client_id.strip():
        raise ValueError("installed-app client_id missing")
    if len(client_id) > 512 or not client_id.endswith(".apps.googleusercontent.com") or any(ch.isspace() for ch in client_id):
        raise ValueError("installed-app client_id is not an official Google client ID")
    auth_uri = config.get("auth_uri")
    token_uri = config.get("token_uri")
    if auth_uri is not None and auth_uri not in OFFICIAL_AUTH_URIS:
        raise ValueError("installed-app auth_uri is not an official Google endpoint")
    if token_uri is not None and token_uri != TOKEN:
        raise ValueError("installed-app token_uri is not the official Google endpoint")
    client_secret = config.get("client_secret")
    if client_secret is not None and (
        not isinstance(client_secret, str)
        or len(client_secret) > 1024
        or any(ch in client_secret for ch in "\r\n")
    ):
        raise ValueError("installed-app client_secret is invalid")
    return client_id, client_secret


def parse_callback_query(query: str) -> dict:
    if len(query) > 16 * 1024:
        raise ValueError("OAuth callback query is too large")
    parsed = urllib.parse.parse_qs(
        query,
        keep_blank_values=True,
        strict_parsing=False,
        max_num_fields=16,
    )
    selected = {}
    limits = {"state": 512, "code": 4096, "error": 256}
    for key, limit in limits.items():
        values = parsed.get(key)
        if values is None:
            continue
        if len(values) != 1 or not values[0] or len(values[0]) > limit:
            raise ValueError("OAuth callback field is missing, duplicated, or oversized: " + key)
        selected[key] = values[0]
    return selected


def receive_callback(server: http.server.HTTPServer, callback_path: str) -> dict:
    result: dict = {}

    class Callback(http.server.BaseHTTPRequestHandler):
        server_version = "LocalReadOnlyVerifier"
        sys_version = ""

        def reply(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != callback_path:
                self.reply(404, b"Not found.")
                return
            try:
                values = parse_callback_query(parsed.query)
            except ValueError:
                self.reply(400, b"Invalid authorization response. Verification remains stopped.")
                return
            if not values:
                self.reply(400, b"Authorization response missing. Verification remains stopped.")
                return
            result.update(values)
            self.reply(
                200,
                b"Authorization response received. Verification continues locally; you may close this tab.",
            )

        def log_message(self, *_):
            pass

    server.RequestHandlerClass = Callback
    server.timeout = 1
    deadline = time.monotonic() + CALLBACK_SECONDS
    while not result and time.monotonic() < deadline:
        server.handle_request()
    return result


def archive_existing_receipt(output: Path) -> Optional[Path]:
    if not output.exists():
        return None
    if not output.is_file():
        raise ValueError("receipt output path exists and is not a file")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    archive = output.with_name(output.stem + ".previous-" + stamp + output.suffix)
    if archive.exists():
        archive = output.with_name(
            output.stem + ".previous-" + stamp + "-" + secrets.token_hex(4) + output.suffix
        )
    output.replace(archive)
    return archive


def write_receipt(output: Path, receipt: dict) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    archive_existing_receipt(output)
    temporary = output.with_name(output.name + ".tmp-" + secrets.token_hex(8))
    try:
        temporary.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        temporary.replace(output)
        if json.loads(output.read_text(encoding="utf-8")) != receipt:
            output.unlink(missing_ok=True)
            raise ValueError("receipt readback verification failed")
    finally:
        temporary.unlink(missing_ok=True)


def run(config_path: Path, output: Path) -> int:
    client_id, client_secret = load_installed_config(config_path)
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode().rstrip("=")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(24)
    callback_path = "/oauth2callback/" + secrets.token_urlsafe(18)
    server = http.server.HTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    redirect = f"http://127.0.0.1:{server.server_port}{callback_path}"
    query = {
        "client_id": client_id,
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "online",
        "include_granted_scopes": "false",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "consent",
    }
    authorization_url = AUTH + "?" + urllib.parse.urlencode(query)
    webbrowser.open(authorization_url)
    try:
        result = receive_callback(server, callback_path)
    finally:
        server.server_close()
    if result.get("error"):
        raise ValueError("Google authorization was not approved")
    if result.get("state") != state or not result.get("code"):
        raise ValueError("OAuth callback missing, timed out, or state mismatch")

    payload = {
        "client_id": client_id,
        "code": result["code"],
        "code_verifier": verifier,
        "redirect_uri": redirect,
        "grant_type": "authorization_code",
    }
    if client_secret:
        payload["client_secret"] = client_secret
    token = post(TOKEN, payload)
    access = token.get("access_token")
    granted = set(str(token.get("scope", "")).split())
    token_type = token.get("token_type")
    if not isinstance(access, str) or not access:
        raise ValueError("OAuth access token missing")
    refresh = token.get("refresh_token")
    revocation_target = refresh if isinstance(refresh, str) and refresh else access

    receipt = None
    verification_error = None
    try:
        if not isinstance(token_type, str) or token_type.casefold() != "bearer":
            raise ValueError("OAuth token type is not Bearer")
        if granted != {SCOPE}:
            raise ValueError("granted scope is not exactly youtube.readonly")
        url = CHANNELS + "?" + urllib.parse.urlencode({"part": "id,snippet", "mine": "true"})
        request = urllib.request.Request(url, headers={"Authorization": "Bearer " + access})
        with API_OPENER.open(request, timeout=30) as response:
            official_observed_at = parse_official_response_time(response.headers.get("Date"))
            data = json.loads(read_limited(response))
        items = data.get("items", [])
        if len(items) != 1:
            raise ValueError("expected exactly one owned channel")
        channel = items[0]
        handle = channel.get("snippet", {}).get("customUrl")
        channel_id = channel.get("id")
        if str(handle).casefold() != EXPECTED_HANDLE.casefold():
            raise ValueError("exact channel handle mismatch")
        if not isinstance(channel_id, str) or CHANNEL_ID_PATTERN.fullmatch(channel_id) is None:
            raise ValueError("official channel ID missing or malformed")
        receipt = {
            "schema": 2,
            "observed_at": official_observed_at.isoformat(),
            "handle": EXPECTED_HANDLE,
            "channel_id": channel_id,
            "verified_scopes": [SCOPE],
            "exact_handle_verified": True,
            "exact_channel_id_pinned": True,
            "youtube_readonly_scope_verified": True,
            "youtube_write_scope_absent": True,
            "portable_verifier_v10_executed": True,
            "oauth_token_revoked": False,
            "verifier_build_id": BUILD_ID,
            "channel_identity_evidence_reference": "official-youtube-data-api-mine-readback",
            "execution_evidence_reference": "portable-v10-one-time-owner-run",
        }
    except Exception as exc:
        verification_error = exc

    try:
        revoked = revoke(revocation_target)
    except Exception:
        revoked = False
    if not revoked:
        raise ValueError("access token revocation could not be verified; no receipt written")
    if verification_error is not None:
        raise verification_error
    if receipt is None:
        raise ValueError("channel verification did not produce a receipt")
    receipt["oauth_token_revoked"] = True
    write_receipt(output, receipt)
    print("PASS_READONLY_OWNER_CONTROL")
    print("RECEIPT=" + str(output))
    return 0


def guided_paths() -> Tuple[Path, Path]:
    try:
        import tkinter as tk
        from tkinter import filedialog

        window = tk.Tk()
        window.withdraw()
        window.attributes("-topmost", True)
        selected = filedialog.askopenfilename(
            parent=window,
            title="Select the owner-controlled Google installed-app OAuth JSON",
            filetypes=[("JSON files", "*.json")],
        )
        window.destroy()
    except Exception as exc:
        raise ValueError("secure file chooser unavailable: " + type(exc).__name__) from exc
    if not selected:
        raise ValueError("owner cancelled OAuth client selection")
    downloads = Path.home() / "Downloads"
    return Path(selected), downloads / "ch1-owner-control-receipt.json"


def show_guided_error(message: str) -> None:
    """Keep double-click failures visible without adding a success confirmation click."""
    try:
        import tkinter as tk
        from tkinter import messagebox

        window = tk.Tk()
        window.withdraw()
        window.attributes("-topmost", True)
        messagebox.showerror("Read-only verification stopped safely", message, parent=window)
        window.destroy()
    except Exception:
        pass


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--guided", action="store_true")
    parser.add_argument("--client-config", type=Path)
    parser.add_argument("--output", type=Path, default=Path("ch1-owner-control-receipt.json"))
    args = parser.parse_args()
    if sys.version_info < MINIMUM_PYTHON:
        message = "Python 3.11 or newer is required; nothing was installed or changed"
        print("BLOCKED=RuntimeError: " + message)
        if args.guided:
            show_guided_error(message)
        return 1
    try:
        verify_package_integrity()
    except Exception as exc:
        message = type(exc).__name__ + ": " + str(exc)
        print("BLOCKED=" + message)
        if args.guided:
            show_guided_error(message)
        return 1
    if args.preflight:
        print(
            "POWERSHELL_USED=NO\n"
            "ADMIN_REQUIRED=NO\n"
            "INSTALLATION_REQUIRED=NO\n"
            "OAUTH_SCOPE=" + SCOPE + "\n"
            "TOKEN_PERSISTENCE=NO\n"
            "AUTOMATIC_CHANNEL_WRITE=NO"
        )
        return 0
    if args.guided:
        try:
            args.client_config, args.output = guided_paths()
        except Exception as exc:
            message = type(exc).__name__ + ": " + str(exc)
            print("BLOCKED=" + message)
            show_guided_error(message)
            return 1
    if not args.client_config:
        parser.error("--guided or --client-config is required for owner-authorized verification")
    try:
        return run(args.client_config, args.output)
    except Exception as exc:
        message = type(exc).__name__ + ": " + str(exc)
        print("BLOCKED=" + message)
        if args.guided:
            show_guided_error(message)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
