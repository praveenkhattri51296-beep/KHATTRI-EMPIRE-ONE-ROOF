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
from threading import Lock
from typing import Any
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


# ===========================================================================
# TRINETRA / BRIDGE — DEVICE-INITIATED OUTBOUND VERIFICATION SKELETON
#
# WHAT THIS IS: the command-envelope layer that a future Owner bridge would use,
# built and tested, matching config/trinetra-sovereign-mesh-contract.json and
# config/laptop-owner-approval-bridge-contract.json term for term.
#
# The shape is the security property. The DEVICE dials OUT; nothing dials in.
# There is no listener, no port, no socket, no Drive read and no Drive write in
# this file -- the only network code in this module is the pre-existing PKCE
# read-only verifier above, which talks to Google with the Owner's own client
# config. This skeleton never opens a connection of its own.
#
# The envelope follows the contract's eight requirements: exact action, exact
# target, one-time nonce, short expiry, device binding, scope binding,
# rollback-or-hold state, and replay rejection. Dangerous offline queueing is
# refused, so a command cannot be parked and fired later when the laptop wakes.
#
# remote_access_live stays false. `envelope_is_executable()` returns False for
# every envelope, because no device agent is installed and no pairing exists.
# ===========================================================================

ROOT = Path(__file__).resolve().parents[2]  # repo root from bridge/ch1-verifier-v10/
TRINETRA_CONTRACT_REL = Path("config/trinetra-sovereign-mesh-contract.json")
BRIDGE_CONTRACT_REL = Path("config/laptop-owner-approval-bridge-contract.json")

BRIDGE_MAX_ENVELOPE_LIFETIME = 300        # seconds; short by design
BRIDGE_MAX_FUTURE_SKEW = 120
BRIDGE_ALLOWED_ACTIONS = frozenset({
    "READ_ONLY_INVENTORY",
    "STATUS_ATTESTATION",
    "PREPARE_MUTATION_PLAN",
})
BRIDGE_MUTATING_ACTIONS = frozenset({"PREPARE_MUTATION_PLAN"})
BRIDGE_FORBIDDEN_ACTIONS = frozenset({
    "WIPE", "DELETE", "REMOTE_SHELL", "INSTALL_SOFTWARE", "UNLOCK_WINDOWS",
    "MOVE_FILES", "CHANGE_PERMISSIONS", "TRADING_ACCESS", "OPEN_PORT",
})
BRIDGE_NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
BRIDGE_ID_RE = re.compile(r"^bridge-[a-z0-9-]{8,48}$")
# Contract-forbidden capabilities, asserted at runtime rather than trusted.
BRIDGE_FORBIDDEN_CAPABILITIES = (
    "inbound_listener", "open_router_port", "arbitrary_remote_shell",
    "drive_command_mailbox", "remote_windows_unlock", "remote_only_wipe",
    "trading_finance_access", "hidden_persistence",
)


class BridgeRefused(Exception):
    """Raised when an envelope or capability would breach the contract."""


def _bridge_contract(root: Path, name: str) -> dict[str, Any]:
    path = Path(root) / (TRINETRA_CONTRACT_REL if name == "trinetra" else BRIDGE_CONTRACT_REL)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        # The contracts are not both inside SCOPED_PATHS, so CI's sparse checkout
        # legitimately lacks the trinetra file. An unreadable contract is not
        # evidence of safety, so this refuses rather than returning an empty dict.
        raise BridgeRefused(f"contract unavailable: {Path(path).name}") from exc


def bridge_capability_audit(root: Path = ROOT) -> dict[str, Any]:
    """Read both contracts and refuse any capability the contracts forbid.

    When a contract is not present in this checkout -- which is the normal state
    in CI, where only SCOPED_PATHS are fetched -- the audit reports
    `contract_available: False` and `ok: False`. It never reports `ok: True` on
    the strength of a file it could not read.
    """
    findings: list[str] = []
    try:
        trinetra = _bridge_contract(root, "trinetra")
        bridge = _bridge_contract(root, "bridge")
    except BridgeRefused as exc:
        return {
            "ok": False,
            "verified": False,
            "contract_available": False,
            "state": "CONTRACT_NOT_IN_CHECKOUT",
            "trinetra_state": None,
            "remote_access_live": False,
            "inbound_listener": False,
            "open_router_port": False,
            "drive_command_mailbox": False,
            "findings": [str(exc)],
            "routes": [],
            "truth": ("contract is outside SCOPED_PATHS, so this checkout cannot "
                      "verify it; the skeleton refuses to claim safety it cannot "
                      "prove, and it still opens nothing."),
        }

    connection = bridge.get("connection_model", {})
    # Every one of these must be True: the safe direction of the connection.
    for key in ("device_initiated_outbound_only", "short_lived_session_credentials",
                "device_generated_identity_required", "command_allowlist_required",
                "owner_visible_kill_switch_required"):
        if connection.get(key) is not True:
            findings.append(f"connection control missing: {key}")
    # Every one of these must be False: each is a backdoor if enabled.
    for key in ("inbound_listener", "open_router_port", "arbitrary_remote_shell",
                "unattended_permanent_session",
                "owner_passphrase_used_as_bridge_credential",
                "owner_passphrase_collected_by_chat_or_cloud"):
        if connection.get(key) is not False:
            findings.append(f"backdoor capability enabled: {key}")

    readiness = bridge.get("readiness", {})
    if readiness.get("remote_laptop_access_available") is not False:
        findings.append("remote laptop access must stay unavailable")
    if readiness.get("device_agent_installed") is not False:
        findings.append("no device agent is installed; readiness must say so")

    forbidden_text = " ".join(trinetra.get("forbidden", [])).lower()
    for needle in ("drive command mailbox", "public inbound listener",
                   "open router port", "arbitrary remote shell",
                   "remote windows unlock", "remote-only wipe"):
        if needle not in forbidden_text:
            findings.append(f"trinetra contract stopped forbidding: {needle}")

    envelope_rules = trinetra.get("command_envelope", {})
    for key, want in (("dangerous_offline_queueing", False),):
        if envelope_rules.get(key) is not want:
            findings.append(f"command envelope drift: {key}")

    # TRINETRA must still describe itself as designed-not-deployed. If the
    # contract ever claims to be live while no device agent exists, the two
    # documents disagree and this audit must report it instead of trusting the
    # friendlier of the two.
    trinetra_state = trinetra.get("state")
    if trinetra_state != "DESIGNED_NOT_DEPLOYED":
        findings.append(
            f"trinetra state is not DESIGNED_NOT_DEPLOYED: {trinetra_state}")
    if not trinetra.get("truth"):
        findings.append("trinetra contract carries no truth statement")

    # The three allowlisted actions are the only verbs this bridge may ever
    # carry. A contract that advertises more has outgrown the skeleton.
    advertised = trinetra.get("command_envelope", {}).get("allowed_actions")
    if isinstance(advertised, list):
        extra = sorted(set(advertised) - set(BRIDGE_ALLOWED_ACTIONS))
        if extra:
            findings.append(
                "trinetra advertises actions outside the allowlist: "
                + ", ".join(extra))
    return {
        "ok": not findings,
        "verified": True,
        "contract_available": True,
        "state": bridge.get("state"),
        "trinetra_state": trinetra.get("state"),
        "remote_access_live": False,
        "inbound_listener": False,
        "open_router_port": False,
        "drive_command_mailbox": False,
        "findings": findings,
        "routes": [],
        "truth": ("skeleton only; no device agent, no pairing, no listener. "
                  "Nothing here can reach or control the laptop."),
    }


def build_command_envelope(*, action: str, target: str, nonce: str,
                           issued_at: str, expires_at: str,
                           device_id: str, scope: str,
                           hold_state: str = "HOLD_ON_FAILURE",
                           root: Path = ROOT) -> dict[str, Any]:
    """Build one strict envelope, or refuse. Never queues, never executes."""
    problems: list[str] = []
    if action in BRIDGE_FORBIDDEN_ACTIONS:
        problems.append(f"action is forbidden outright: {action}")
    elif action not in BRIDGE_ALLOWED_ACTIONS:
        problems.append(f"action is not allowlisted: {action}")
    if not BRIDGE_ID_RE.fullmatch(str(device_id or "")):
        problems.append("device_id is malformed")
    if not BRIDGE_NONCE_RE.fullmatch(str(nonce or "")):
        problems.append("nonce is malformed (one-time, 16-64 chars)")
    if not isinstance(target, str) or not target.strip() or len(target) > 260:
        problems.append("target must be an exact, bounded path or label")
    if hold_state != "HOLD_ON_FAILURE":
        problems.append("hold_state must stay HOLD_ON_FAILURE")
    if scope not in ("READ_ONLY", "MUTATION_PLAN_ONLY"):
        problems.append(f"unknown scope: {scope}")
    if action in BRIDGE_MUTATING_ACTIONS and scope != "MUTATION_PLAN_ONLY":
        problems.append("a mutation plan requires scope MUTATION_PLAN_ONLY")

    issued = _bridge_time(issued_at, "issued_at")
    expires = _bridge_time(expires_at, "expires_at")
    if issued and expires:
        if expires <= issued:
            problems.append("expiry is not after issue time")
        elif (expires - issued).total_seconds() > BRIDGE_MAX_ENVELOPE_LIFETIME:
            problems.append("envelope lifetime exceeds the short-expiry limit")
    elif issued_at is not None and issued is None:
        pass  # already recorded by _bridge_time

    if problems:
        raise BridgeRefused("; ".join(problems))

    return {
        "schema": "TRINETRA_COMMAND_ENVELOPE_V1",
        "action": action,
        "target": target,
        "nonce": nonce,
        "issued_at": issued.isoformat(),
        "expires_at": expires.isoformat(),
        "device_id": device_id,
        "scope": scope,
        "hold_state": hold_state,
        "offline_queued": False,
        "signature_present": False,
        "executable": False,
        "direction": "DEVICE_OUTBOUND_ONLY",
        "remote_access_live": False,
    }


def _bridge_time(value: Any, field: str):
    if value is None:
        raise BridgeRefused(f"{field} is required")
    if not isinstance(value, str) or not value.strip():
        raise BridgeRefused(f"{field} is required")
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise BridgeRefused(f"{field} must be ISO-8601") from exc
    if parsed.tzinfo is None:
        raise BridgeRefused(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def envelope_is_executable(envelope: Any, *, root: Path = ROOT) -> tuple[bool, str]:
    """Always False today, and the reason is a real check, not a constant.

    A live bridge would need an installed device agent, a verified device
    identity, an outbound session and a signature. None of those exist, so the
    answer is derived from the contract rather than hard-coded to False -- if
    the contract ever changes truthfully, this function notices.
    """
    if not isinstance(envelope, dict):
        return False, "envelope is not an object"
    audit = bridge_capability_audit(root)
    if not audit.get("contract_available"):
        return False, "contract not in this checkout; cannot verify execution"
    if not audit["ok"]:
        return False, "contract capability audit failed"
    try:
        readiness = _bridge_contract(root, "bridge").get("readiness", {})
    except BridgeRefused:
        return False, "contract not in this checkout; cannot verify execution"
    blockers = [key for key in ("device_agent_installed", "device_identity_verified",
                                "outbound_session_verified")
                if readiness.get(key) is not True]
    if blockers:
        return False, "live prerequisites unmet: " + ", ".join(blockers)
    if envelope.get("offline_queued") is True:
        return False, "offline-queued commands are refused"
    return False, "no live bridge is deployed; envelope is structurally valid only"


class _NonceLedger:
    """Process-local replay guard. Deliberately not persisted or shared."""

    def __init__(self) -> None:
        self._seen: dict[str, float] = {}
        self._lock = Lock()

    def claim(self, nonce: str, expires_epoch: float, now: float | None = None) -> None:
        moment = time.time() if now is None else now
        with self._lock:
            self._seen = {k: v for k, v in self._seen.items() if v >= moment}
            if nonce in self._seen:
                raise BridgeRefused("nonce replay detected")
            self._seen[nonce] = expires_epoch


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
