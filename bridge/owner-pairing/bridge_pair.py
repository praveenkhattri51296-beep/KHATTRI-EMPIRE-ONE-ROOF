#!/usr/bin/env python3
"""KHATTRI SUPREME V1 - Owner-only one-time pairing for the laptop bridge.

WHAT THIS IS
------------
The *pairing ceremony* described by
``config/laptop-owner-approval-bridge-contract.json`` and
``config/trinetra-sovereign-mesh-contract.json``, built as a portable,
CMD + Python tool the Owner runs ON THE LAPTOP.  It establishes, once and
locally, that one laptop device identity is accepted by the Owner:

  1. ``--init``      generate a fresh device Ed25519 key on this laptop
                     (private key never leaves ``pairing-state/.secure/``).
  2. ``--request``   write a short-lived, one-time pairing request and show
                     the device fingerprint on the laptop screen.
  3. ``--approve``   the Owner signs the request with the Owner key
                     (``owner-priv.pem`` from the local vault; the tool only
                     hands the path to OpenSSL - the key is never printed,
                     copied or loaded into Python).
  4. ``--confirm``   verify the signature against the PINNED Owner public
                     key (Drive ``owner-pub.pem``), consume the one-time
                     code, and write a secret-free ``pairing-receipt.json``.
  5. ``--session``   (optional) mint one short-lived session credential.
                     It is printed once and stored only as a SHA-256.
  6. ``--revoke``    unpair: delete the device key and every receipt.

WHAT THIS IS NOT
----------------
* No transport.  There is no listener, no socket, no port, no Drive mailbox
  and no remote shell in this file.  A pairing receipt authorises a *future*
  separately-reviewed outbound session; by itself it reaches nothing.
* No contract flag is flipped.  The repository contract keeps saying
  "no device agent / no remote access" until an independently observed live
  session exists.  Pairing state lives only in ``pairing-state/``.
* The retired ``BRIDGE-LAPTOP`` key is NOT used.  Its private key must not
  be reused; only its Ed25519 design pattern lives on here.

Hard rules enforced here (contract term by contract term)
---------------------------------------------------------
  device_initiated_outbound_only     -> zero network code (tested)
  short_lived_session_credentials    -> session TTL <= 900 s, hashed at rest
  device_generated_identity_required -> key is generated on the laptop
  command_allowlist_required         -> only the three read-only verbs
  owner_visible_kill_switch_required -> STOP / PAUSE.flag / SECURITY-HALT.flag
                                         block request, confirm and session
  Ed25519 + RFC8785 canonical JSON   -> ASCII-only sorted-key payload
  trust anchor pinned out-of-band    -> Owner pub key pinned in source, and
                                         ``--owner-pub`` must match the pin
  one-time nonce / replay rejected   -> pairing code consumed on confirm
  maximum_signature_age 300 s        -> approval lifetime capped at 300 s

Stdlib only (Python 3.11+) plus the system ``openssl`` binary.  No install,
no Administrator, no PowerShell, no policy bypass.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

MINIMUM_PYTHON = (3, 11)
SCHEMA_REQUEST = "KHATTRI_OWNER_PAIRING_REQUEST_V1"
SCHEMA_APPROVAL = "KHATTRI_OWNER_PAIRING_APPROVAL_V1"
SCHEMA_RECEIPT = "KHATTRI_OWNER_PAIRING_RECEIPT_V1"
SCHEMA_SESSION = "KHATTRI_OWNER_PAIRING_SESSION_V1"
SCHEMA_DEVICE = "KHATTRI_OWNER_PAIRING_DEVICE_V1"
SCHEMA_REVOKED = "KHATTRI_OWNER_PAIRING_REVOKED_V1"

TOOL_VERSION = "1.0.0"

# --------------------------------------------------------------------------
# Trust anchor: the Owner's Ed25519 public key.  This is the same approved,
# public-only Drive object the CH1 gate pins (owner-pub.pem, ID
# 1Gxp7CT8kKUqiPgXSW73LKkfI4A5pC3k3).  A public key that arrives with a
# request is never authority; only this pin is.
# --------------------------------------------------------------------------
ED25519_SPKI_HEADER = bytes.fromhex("302a300506032b6570032100")
TRUSTED_OWNER_ED25519_SPKI = ED25519_SPKI_HEADER + bytes.fromhex(
    "7e917cd3fc788e36360d4435c6b307ea"
    "b5dc856edab9ec9ca8f75d0a4a1e40f9"
)
TRUSTED_OWNER_FINGERPRINT_SHA256 = hashlib.sha256(TRUSTED_OWNER_ED25519_SPKI).hexdigest()

# Exact contract the approval is bound to.  Drift = refuse (fail closed).
PINNED_CONTRACT_NAME = "config/laptop-owner-approval-bridge-contract.json"
PINNED_CONTRACT_SHA256 = "20737f476cd2c9087e66ec4787887f0780d940f6198cbba4b2a3638d77599010"

# The only verbs a paired device may ever carry (trinetra contract).
ALLOWED_ACTIONS = ("READ_ONLY_INVENTORY", "STATUS_ATTESTATION", "PREPARE_MUTATION_PLAN")
SCOPE = "READ_ONLY"

MAX_APPROVAL_LIFETIME_SECONDS = 300          # contract: maximum_signature_age_seconds
MIN_REQUEST_TTL_SECONDS = 60
DEFAULT_REQUEST_TTL_SECONDS = 600
MAX_REQUEST_TTL_SECONDS = 3600
DEFAULT_SESSION_TTL_SECONDS = 900
MAX_SESSION_TTL_SECONDS = 900

ACTION_PAIR_DEVICE = "PAIR_DEVICE"
APPROVAL_TARGET = "pairing-receipt.json"

CANONICAL_WINDOWS_ROOT = Path(r"D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1")
LEGACY_WINDOWS_ROOT = Path(r"D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11")
KILL_SWITCHES = ("STOP", "PAUSE.flag", "runtime/SECURITY-HALT.flag")

HEX64 = re.compile(r"^[0-9a-f]{64}$")
DEVICE_ID_RE = re.compile(r"^bridge-[0-9a-f]{16}$")
ASCII_PRINTABLE = re.compile(r"^[\x20-\x7e]*$")

STATE_DIR_NAME = "pairing-state"
SECURE_DIR_NAME = ".secure"


class Refused(Exception):
    """A contract, state or verification rule blocked the action."""


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_z(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise Refused(f"{field} is required")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise Refused(f"{field} must be ISO-8601 UTC") from exc
    if parsed.tzinfo is None:
        raise Refused(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def canonical_json(payload: dict) -> bytes:
    """RFC8785-compatible encoding for the ASCII string / int / bool / null /
    string-list subset this tool signs (sorted keys, no whitespace)."""
    for key, value in payload.items():
        if not ASCII_PRINTABLE.match(str(key)):
            raise Refused("payload key is not ASCII")
        if isinstance(value, str) and not ASCII_PRINTABLE.match(value):
            raise Refused("payload value is not ASCII")
        if isinstance(value, float):
            raise Refused("floats are not allowed in a signed payload")
        if isinstance(value, (list, tuple)):
            for item in value:
                if not isinstance(item, str) or not ASCII_PRINTABLE.match(item):
                    raise Refused("list payload values must be ASCII strings")
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def format_fingerprint(hex64: str) -> str:
    return " ".join(hex64[i:i + 4] for i in range(0, len(hex64), 4))


def clean_path_arg(raw: object) -> str:
    """Tolerate the cmd.exe trailing-backslash quote artifact (kit convention)."""
    text = "" if raw is None else str(raw)
    value = text.strip()
    while len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
        value = value[1:-1].strip()
    return value


def _is_ed25519_spki(der: bytes) -> bool:
    return (len(der) == len(ED25519_SPKI_HEADER) + 32
            and der.startswith(ED25519_SPKI_HEADER))


def pem_public_ed25519_spki(payload: bytes) -> bytes | None:
    lines = payload.strip().splitlines()
    if (len(lines) < 3 or lines[0] != b"-----BEGIN PUBLIC KEY-----"
            or lines[-1] != b"-----END PUBLIC KEY-----"):
        return None
    try:
        der = base64.b64decode(b"".join(line.strip() for line in lines[1:-1]), validate=True)
    except (binascii.Error, ValueError):
        return None
    return der if _is_ed25519_spki(der) else None


def _write_atomic(path: Path, text: str, *, private: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        mode = (stat.S_IRUSR | stat.S_IWUSR) if private else (stat.S_IRUSR | stat.S_IWUSR | stat.S_IROTH)
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def _write_json(path: Path, payload: dict, *, private: bool = False) -> None:
    _write_atomic(path, json.dumps(payload, indent=2, sort_keys=True) + "\n", private=private)


def _read_json(path: Path, *, max_bytes: int = 256 * 1024) -> dict:
    if path.is_symlink() or not path.is_file():
        raise Refused(f"missing or linked state file: {path.name}")
    if path.stat().st_size > max_bytes:
        raise Refused(f"oversized state file: {path.name}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"unreadable state file: {path.name}") from exc
    if not isinstance(data, dict):
        raise Refused(f"state file is not an object: {path.name}")
    return data


# --------------------------------------------------------------------------
# OpenSSL (Ed25519) - the only external binary this tool runs
# --------------------------------------------------------------------------
def _openssl() -> str:
    binary = shutil.which("openssl")
    if not binary:
        raise Refused("openssl binary not found; nothing was generated or changed")
    return binary


def _run_openssl(args: list[str], *, timeout: int = 20) -> subprocess.CompletedProcess:
    binary = _openssl()
    try:
        return subprocess.run([binary, *args], capture_output=True, check=False, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refused("openssl execution failed") from exc


def _checked(result: subprocess.CompletedProcess, what: str) -> None:
    if result.returncode != 0:
        # Never echo stderr: OpenSSL may name a key path or PEM detail.
        raise Refused(f"openssl {what} failed (rc={result.returncode})")


def generate_device_keypair(secure_dir: Path) -> tuple[bytes, Path]:
    """Create a fresh Ed25519 key with OpenSSL.  Returns (spki_der, priv_path)."""
    secure_dir.mkdir(parents=True, exist_ok=True)
    priv_path = secure_dir / "device-priv.pem"
    pub_path = secure_dir / "device-pub.pem"
    if priv_path.exists() or pub_path.exists():
        raise Refused("device key already exists; use --rotate --confirm-device-fingerprint")
    old_umask = os.umask(0o077)
    try:
        result = _run_openssl(["genpkey", "-algorithm", "ED25519", "-out", str(priv_path)])
        _checked(result, "genpkey")
        result = _run_openssl(["pkey", "-in", str(priv_path), "-pubout", "-out", str(pub_path)])
        _checked(result, "pkey -pubout")
        os.chmod(priv_path, stat.S_IRUSR | stat.S_IWUSR)
        os.chmod(pub_path, stat.S_IRUSR | stat.S_IWUSR)
    except Exception:
        for path in (priv_path, pub_path):
            try:
                if path.exists():
                    path.unlink()
            except OSError:
                pass
        raise
    finally:
        os.umask(old_umask)
    der = pem_public_ed25519_spki(pub_path.read_bytes())
    if der is None:
        raise Refused("generated public key is not an Ed25519 SPKI")
    # Prove the pair matches before anything is recorded.
    probe = secrets.token_bytes(32)
    with tempfile.TemporaryDirectory(prefix="khattri-pairing-") as tmp:
        payload = Path(tmp) / "probe.bin"
        sig = Path(tmp) / "probe.sig"
        payload.write_bytes(probe)
        _checked(_run_openssl(["pkeyutl", "-sign", "-inkey", str(priv_path), "-rawin",
                               "-in", str(payload), "-out", str(sig)]), "pkeyutl -sign")
        if not verify_ed25519(der, probe, sig.read_bytes()):
            raise Refused("generated key pair failed self-verification")
    return der, priv_path


def verify_ed25519(spki_der: bytes, payload: bytes, signature: bytes) -> bool:
    if not _is_ed25519_spki(spki_der) or len(signature) != 64:
        return False
    try:
        binary = _openssl()
    except Refused:
        return False
    # OpenSSL's Ed25519 CLI needs seekable files; use the system temp dir,
    # never the repository or the state directory.
    with tempfile.TemporaryDirectory(prefix="khattri-pairing-verify-") as tmp:
        pub = Path(tmp) / "pub.der"
        data = Path(tmp) / "payload.bin"
        sig = Path(tmp) / "sig.bin"
        pub.write_bytes(spki_der)
        data.write_bytes(payload)
        sig.write_bytes(signature)
        try:
            result = subprocess.run(
                [binary, "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
                 "-inkey", str(pub), "-rawin", "-in", str(data), "-sigfile", str(sig)],
                capture_output=True, check=False, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return False
    return result.returncode == 0


def sign_with_owner_key(owner_priv: Path, payload: bytes) -> bytes:
    """Sign with the Owner's private key.  Only OpenSSL touches the key bytes."""
    if owner_priv.is_symlink() or not owner_priv.is_file():
        raise Refused("owner private key path is missing or a link")
    if owner_priv.stat().st_size > 16 * 1024:
        raise Refused("owner private key file is unexpectedly large")
    with tempfile.TemporaryDirectory(prefix="khattri-pairing-sign-") as tmp:
        data = Path(tmp) / "payload.json"
        sig = Path(tmp) / "payload.sig"
        data.write_bytes(payload)
        _checked(_run_openssl(["pkeyutl", "-sign", "-inkey", str(owner_priv), "-rawin",
                               "-in", str(data), "-out", str(sig)]), "pkeyutl -sign")
        signature = sig.read_bytes()
    if len(signature) != 64:
        raise Refused("owner signature has an unexpected length")
    return signature


def owner_public_from_private(owner_priv: Path) -> bytes | None:
    """Derive the public SPKI from a private key file WITHOUT reading it in Python."""
    if owner_priv.is_symlink() or not owner_priv.is_file():
        return None
    with tempfile.TemporaryDirectory(prefix="khattri-pairing-pub-") as tmp:
        pub = Path(tmp) / "owner-pub.pem"
        result = _run_openssl(["pkey", "-in", str(owner_priv), "-pubout", "-out", str(pub)])
        if result.returncode != 0 or not pub.is_file():
            return None
        return pem_public_ed25519_spki(pub.read_bytes())


# --------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------
class State:
    def __init__(self, home: Path, *, kit_root: Path | None) -> None:
        self.home = Path(home)
        self.secure = self.home / SECURE_DIR_NAME
        self.kit_root = Path(kit_root) if kit_root else None
        self.device_json = self.home / "device.json"
        self.request_json = self.home / "pairing-request.json"
        self.approval_json = self.home / "pairing-approval.json"
        self.receipt_json = self.home / "pairing-receipt.json"
        self.session_json = self.home / "session.json"
        self.revoked_json = self.home / "pairing-revoked.json"

    # -- layout guards ---------------------------------------------------
    def prepare(self, *, with_secure: bool = False) -> None:
        if self.home.is_symlink():
            raise Refused("state home must not be a symbolic link")
        # Pairing state (device key, one-time code, receipts) never lives in a
        # Git work tree: it must stay on the Owner's local disk, out of any
        # repository, Drive-synced repo clone or CI checkout.
        for ancestor in [self.home.resolve(), *self.home.resolve().parents]:
            if (ancestor / ".git").exists():
                raise Refused("state directory must not live inside a Git repository; copy this folder OUTSIDE any repo")
        self.home.mkdir(parents=True, exist_ok=True)
        if with_secure:
            if self.secure.is_symlink():
                raise Refused("secure directory must not be a symbolic link")
            self.secure.mkdir(mode=0o700, exist_ok=True)
            try:
                os.chmod(self.secure, 0o700)
            except OSError:
                pass  # Windows: NTFS ACLs apply instead; reported, not hidden.

    def refuse_if_inside(self, candidate: Path, *, what: str) -> None:
        try:
            resolved = candidate.resolve()
            home = self.home.resolve()
            tool_dir = Path(__file__).resolve().parent
        except OSError as exc:
            raise Refused(f"cannot resolve {what} path") from exc
        if resolved == home or home in resolved.parents or resolved == tool_dir or tool_dir in resolved.parents:
            raise Refused(f"{what} must not live inside the pairing tool or its state")

    # -- kill switch -----------------------------------------------------
    def kill_switch(self) -> dict:
        roots: list[Path] = []
        if self.kit_root is not None:
            roots.append(self.kit_root)
        elif os.name == "nt":
            roots.extend(root for root in (CANONICAL_WINDOWS_ROOT, LEGACY_WINDOWS_ROOT) if root.is_dir())
        if not roots:
            return {"checked": False, "kit_root": None, "tripped": [], "note": "no kit root given or found"}
        tripped: list[str] = []
        for root in roots:
            for rel in KILL_SWITCHES:
                if (root / rel).exists():
                    tripped.append(f"{root.name}/{rel}")
        return {"checked": True, "kit_root": str(roots[0]), "tripped": tripped}

    def require_no_kill_switch(self) -> None:
        switch = self.kill_switch()
        if switch["tripped"]:
            raise Refused("owner kill switch is active: " + ", ".join(switch["tripped"]))

    # -- device ----------------------------------------------------------
    def load_device(self) -> dict:
        device = _read_json(self.device_json)
        if device.get("schema") != SCHEMA_DEVICE:
            raise Refused("device.json schema drift")
        if not DEVICE_ID_RE.fullmatch(str(device.get("device_id", ""))):
            raise Refused("device_id malformed")
        if not HEX64.fullmatch(str(device.get("device_fingerprint_sha256", ""))):
            raise Refused("device fingerprint malformed")
        return device

    def verify_device_key_on_disk(self, device: dict) -> None:
        pub_path = self.secure / "device-pub.pem"
        priv_path = self.secure / "device-priv.pem"
        if pub_path.is_symlink() or priv_path.is_symlink() or not pub_path.is_file() or not priv_path.is_file():
            raise Refused("device key files missing; run --init")
        der = pem_public_ed25519_spki(pub_path.read_bytes())
        if der is None or sha256_bytes(der) != device["device_fingerprint_sha256"]:
            raise Refused("device public key on disk does not match device.json")

    # -- request ---------------------------------------------------------
    def load_request(self) -> dict | None:
        if not self.request_json.exists():
            return None
        return _read_json(self.request_json)

    # -- receipt ---------------------------------------------------------
    def load_receipt(self) -> dict | None:
        if not self.receipt_json.exists():
            return None
        return _read_json(self.receipt_json)


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------
def cmd_init(state: State, *, rotate: bool, confirm_fingerprint: str | None,
             with_dpapi: bool) -> dict:
    if with_dpapi:
        raise Refused("DPAPI wrapping is not implemented in this version; refusing rather than pretending")
    state.prepare(with_secure=True)
    existing = state.device_json.exists()
    if existing:
        if not rotate:
            raise Refused("device already initialised; use --rotate --confirm-device-fingerprint <hex>")
        device = state.load_device()
        wanted = clean_path_arg(confirm_fingerprint).lower().replace(" ", "")
        if wanted != device["device_fingerprint_sha256"]:
            raise Refused("rotation requires the exact current device fingerprint")
        # Remove the old identity completely before a new one is created.
        for path in (state.secure / "device-priv.pem", state.secure / "device-pub.pem"):
            if path.exists():
                path.unlink()
        state.device_json.unlink()
    der, _priv = generate_device_keypair(state.secure)
    fingerprint = sha256_bytes(der)
    device = {
        "schema": SCHEMA_DEVICE,
        "device_id": "bridge-" + fingerprint[:16],
        "device_fingerprint_sha256": fingerprint,
        "device_public_spki_b64": base64.b64encode(der).decode("ascii"),
        "created_utc": iso_z(now_utc()),
        "rotated": bool(existing),
        "private_key_location": "pairing-state/.secure/device-priv.pem",
        "private_key_printed_or_copied": False,
        "dpapi_wrapped": False,
    }
    _write_json(state.device_json, device, private=True)
    return device


def cmd_request(state: State, *, ttl_seconds: int, kit_root_label: str | None) -> dict:
    if not MIN_REQUEST_TTL_SECONDS <= ttl_seconds <= MAX_REQUEST_TTL_SECONDS:
        raise Refused(f"--ttl-seconds must be between {MIN_REQUEST_TTL_SECONDS} and {MAX_REQUEST_TTL_SECONDS}")
    state.prepare()
    state.require_no_kill_switch()
    if state.load_receipt() is not None:
        raise Refused("device already paired; revoke first to pair again")
    device = state.load_device()
    state.verify_device_key_on_disk(device)
    previous = state.load_request()
    if previous is not None and previous.get("pairing_code_present") is True and not previous.get("consumed"):
        age = (now_utc() - parse_iso_z(previous["issued_at"], "issued_at")).total_seconds()
        if age < 30:
            raise Refused("a fresh request was just written; wait 30 s before replacing it")
    issued = now_utc()
    expires = issued + timedelta(seconds=ttl_seconds)
    code = secrets.token_urlsafe(32)
    request = {
        "schema": SCHEMA_REQUEST,
        "tool_version": TOOL_VERSION,
        "device_id": device["device_id"],
        "device_fingerprint_sha256": device["device_fingerprint_sha256"],
        "device_public_spki_b64": device["device_public_spki_b64"],
        "owner_trust_anchor_fingerprint_sha256": TRUSTED_OWNER_FINGERPRINT_SHA256,
        "contract_name": PINNED_CONTRACT_NAME,
        "contract_sha256": PINNED_CONTRACT_SHA256,
        "action": ACTION_PAIR_DEVICE,
        "scope": SCOPE,
        "allowed_actions": list(ALLOWED_ACTIONS),
        "issued_at": iso_z(issued),
        "expires_at": iso_z(expires),
        "pairing_code": code,            # local one-time nonce; wiped on --confirm
        "pairing_code_present": True,
        "consumed": False,
        "kit_root": kit_root_label,
    }
    _write_json(state.request_json, request, private=True)
    # The console shows the fingerprint and the trust anchor - never the code,
    # never key bytes.  The code stays inside the local request file only.
    return {
        "request": request,
        "display": {
            "device_id": device["device_id"],
            "device_fingerprint": format_fingerprint(device["device_fingerprint_sha256"]),
            "owner_trust_anchor_fingerprint": format_fingerprint(TRUSTED_OWNER_FINGERPRINT_SHA256),
            "expires_at": iso_z(expires),
        },
    }


def cmd_approve(state: State, *, owner_priv: Path, owner_pub: Path | None,
                confirm_fingerprint: str) -> dict:
    state.prepare()
    state.refuse_if_inside(Path(owner_priv), what="owner private key")
    device = state.load_device()
    state.verify_device_key_on_disk(device)
    wanted = clean_path_arg(confirm_fingerprint).lower().replace(" ", "")
    if wanted != device["device_fingerprint_sha256"]:
        raise Refused("--device-fingerprint does not match this laptop's device; look at the screen and retry")

    request = state.load_request()
    if request is None:
        raise Refused("no pairing request; run --request first")
    if request.get("consumed") is True or request.get("pairing_code_present") is not True:
        raise Refused("pairing request already consumed")
    if request.get("schema") != SCHEMA_REQUEST:
        raise Refused("pairing request schema drift")
    for key in ("device_id", "device_fingerprint_sha256", "device_public_spki_b64"):
        if request.get(key) != device.get(key):
            raise Refused(f"pairing request {key} does not match this device")
    if request.get("owner_trust_anchor_fingerprint_sha256") != TRUSTED_OWNER_FINGERPRINT_SHA256:
        raise Refused("pairing request names a different owner trust anchor")
    if request.get("contract_sha256") != PINNED_CONTRACT_SHA256:
        raise Refused("pairing request is bound to a different contract")
    request_expires = parse_iso_z(request["expires_at"], "request expires_at")
    if now_utc() >= request_expires:
        raise Refused("pairing request expired; run --request again")

    # Out-of-band confirmation: the Owner's own public key file (if given)
    # must be the pinned trust anchor.  A key that arrives with the request is
    # never authority.
    derived = owner_public_from_private(Path(owner_priv))
    if derived is None:
        raise Refused("owner private key could not be read by OpenSSL")
    if derived != TRUSTED_OWNER_ED25519_SPKI:
        raise Refused("owner key is not the pinned trust anchor (owner-pub.pem); refusing")
    if owner_pub is not None:
        given = Path(owner_pub)
        if given.is_symlink() or not given.is_file() or given.stat().st_size > 8 * 1024:
            raise Refused("--owner-pub is missing, linked or oversized")
        if pem_public_ed25519_spki(given.read_bytes()) != TRUSTED_OWNER_ED25519_SPKI:
            raise Refused("--owner-pub does not match the pinned trust anchor")

    issued = now_utc()
    expires = min(request_expires, issued + timedelta(seconds=MAX_APPROVAL_LIFETIME_SECONDS))
    code = str(request["pairing_code"])
    payload = {
        "schema": SCHEMA_APPROVAL,
        "action": ACTION_PAIR_DEVICE,
        "target": APPROVAL_TARGET,
        "nonce": sha256_bytes(code.encode("ascii")),     # one-time; code itself is not signed into the file
        "issued_at": iso_z(issued),
        "expires_at": iso_z(expires),
        "device_id": device["device_id"],
        "device_fingerprint_sha256": device["device_fingerprint_sha256"],
        "scope": SCOPE,
        "contract_sha256": PINNED_CONTRACT_SHA256,
        "owner_trust_anchor_fingerprint_sha256": TRUSTED_OWNER_FINGERPRINT_SHA256,
        "allowed_actions": list(ALLOWED_ACTIONS),
        "inbound_listener": False,
        "remote_shell": False,
        "unattended_permanent_session": False,
    }
    body = canonical_json(payload)
    signature = sign_with_owner_key(Path(owner_priv), body)
    if not verify_ed25519(TRUSTED_OWNER_ED25519_SPKI, body, signature):
        raise Refused("owner signature did not verify against the pinned trust anchor")
    approval = {
        "schema": SCHEMA_APPROVAL,
        "payload": payload,
        "payload_sha256": sha256_bytes(body),
        "payload_canonical_b64": base64.b64encode(body).decode("ascii"),
        "signature_b64": base64.b64encode(signature).decode("ascii"),
        "signed_by_owner_fingerprint_sha256": TRUSTED_OWNER_FINGERPRINT_SHA256,
        "owner_key_file_read_by_python": False,
    }
    _write_json(state.approval_json, approval)
    return approval


def cmd_confirm(state: State, *, approval_path: Path | None) -> dict:
    state.prepare()
    state.require_no_kill_switch()
    if state.load_receipt() is not None:
        raise Refused("device already paired; revoke first to pair again")
    device = state.load_device()
    state.verify_device_key_on_disk(device)
    request = state.load_request()
    if request is None:
        raise Refused("no pairing request; run --request first")
    if request.get("consumed") is True or request.get("pairing_code_present") is not True:
        raise Refused("pairing request already consumed (replay refused)")
    if request.get("schema") != SCHEMA_REQUEST:
        raise Refused("pairing request schema drift")
    for key in ("device_id", "device_fingerprint_sha256", "device_public_spki_b64",
                "owner_trust_anchor_fingerprint_sha256", "contract_sha256", "action", "scope"):
        if request.get(key) is None:
            raise Refused(f"pairing request lacks {key}")

    source = Path(approval_path) if approval_path else state.approval_json
    approval = _read_json(source)
    if approval.get("schema") != SCHEMA_APPROVAL:
        raise Refused("approval schema drift")
    payload = approval.get("payload")
    if not isinstance(payload, dict) or payload.get("schema") != SCHEMA_APPROVAL:
        raise Refused("approval payload missing")
    try:
        body = base64.b64decode(str(approval.get("payload_canonical_b64", "")), validate=True)
        signature = base64.b64decode(str(approval.get("signature_b64", "")), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise Refused("approval encoding is invalid") from exc
    if canonical_json(payload) != body:
        raise Refused("approval payload does not match its canonical bytes")
    if sha256_bytes(body) != approval.get("payload_sha256"):
        raise Refused("approval payload hash mismatch")
    if not verify_ed25519(TRUSTED_OWNER_ED25519_SPKI, body, signature):
        raise Refused("owner signature invalid for the pinned trust anchor")

    # Field-by-field binding to THIS request, device and contract.
    if payload.get("action") != ACTION_PAIR_DEVICE or request.get("action") != ACTION_PAIR_DEVICE:
        raise Refused("approval action is not PAIR_DEVICE")
    if payload.get("target") != APPROVAL_TARGET:
        raise Refused("approval target drift")
    if payload.get("scope") != SCOPE or request.get("scope") != SCOPE:
        raise Refused("approval scope drift")
    if tuple(payload.get("allowed_actions", ())) != ALLOWED_ACTIONS:
        raise Refused("approval advertises actions outside the allowlist")
    for key in ("device_id", "device_fingerprint_sha256"):
        if payload.get(key) != device.get(key) or request.get(key) != device.get(key):
            raise Refused(f"approval {key} is not this device")
    if payload.get("owner_trust_anchor_fingerprint_sha256") != TRUSTED_OWNER_FINGERPRINT_SHA256:
        raise Refused("approval trust anchor drift")
    if payload.get("contract_sha256") != PINNED_CONTRACT_SHA256 or request.get("contract_sha256") != PINNED_CONTRACT_SHA256:
        raise Refused("approval contract drift")
    for key in ("inbound_listener", "remote_shell", "unattended_permanent_session"):
        if payload.get(key) is not False:
            raise Refused(f"approval must keep {key} false")
    if payload.get("nonce") != sha256_bytes(str(request["pairing_code"]).encode("ascii")):
        raise Refused("approval nonce is not this request's one-time code")

    issued = parse_iso_z(payload["issued_at"], "issued_at")
    expires = parse_iso_z(payload["expires_at"], "expires_at")
    if expires <= issued:
        raise Refused("approval expiry is not after issue time")
    if (expires - issued).total_seconds() > MAX_APPROVAL_LIFETIME_SECONDS:
        raise Refused("approval lifetime exceeds the contract maximum of 300 s")
    moment = now_utc()
    if moment < issued - timedelta(seconds=120):
        raise Refused("approval issued in the future beyond clock skew")
    if moment >= expires:
        raise Refused("approval expired; run --request then --approve again")
    request_expires = parse_iso_z(request["expires_at"], "request expires_at")
    if moment >= request_expires:
        raise Refused("pairing request expired")

    receipt = {
        "schema": SCHEMA_RECEIPT,
        "paired": True,
        "tool_version": TOOL_VERSION,
        "device_id": device["device_id"],
        "device_fingerprint_sha256": device["device_fingerprint_sha256"],
        "owner_trust_anchor_fingerprint_sha256": TRUSTED_OWNER_FINGERPRINT_SHA256,
        "owner_signature_verified": True,
        "approval_payload_sha256": approval["payload_sha256"],
        "contract_name": PINNED_CONTRACT_NAME,
        "contract_sha256": PINNED_CONTRACT_SHA256,
        "scope": SCOPE,
        "allowed_actions": list(ALLOWED_ACTIONS),
        "paired_at_utc": iso_z(moment),
        "approval_expires_at_utc": iso_z(expires),
        "pairing_code_consumed": True,
        "approval_source": "local" if approval_path is None else "external-file",
        "transport": "NONE_PAIRING_ONLY",
        "remote_access_live": False,
        "inbound_listener": False,
        "remote_shell": False,
        "secret_material_in_receipt": False,
        "truth": ("Owner-signed pairing recorded on this laptop only. No listener, session or remote "
                  "access exists until a separately reviewed outbound transport verifies this receipt."),
    }
    _write_json(state.receipt_json, receipt)
    # Consume the one-time code: rewrite the request without it.
    consumed = dict(request)
    consumed["pairing_code"] = None
    consumed["pairing_code_present"] = False
    consumed["consumed"] = True
    consumed["consumed_at_utc"] = iso_z(moment)
    _write_json(state.request_json, consumed, private=True)
    return receipt


def cmd_session(state: State, *, ttl_seconds: int) -> dict:
    if not 30 <= ttl_seconds <= MAX_SESSION_TTL_SECONDS:
        raise Refused(f"--ttl-seconds must be between 30 and {MAX_SESSION_TTL_SECONDS}")
    state.prepare()
    state.require_no_kill_switch()
    receipt = state.load_receipt()
    if receipt is None or receipt.get("paired") is not True:
        raise Refused("device is not paired")
    device = state.load_device()
    state.verify_device_key_on_disk(device)
    if receipt.get("device_fingerprint_sha256") != device["device_fingerprint_sha256"]:
        raise Refused("receipt does not belong to this device key")
    issued = now_utc()
    expires = issued + timedelta(seconds=ttl_seconds)
    token = secrets.token_urlsafe(32)
    nonce = secrets.token_hex(16)
    session = {
        "schema": SCHEMA_SESSION,
        "device_id": device["device_id"],
        "device_fingerprint_sha256": device["device_fingerprint_sha256"],
        "scope": SCOPE,
        "allowed_actions": list(ALLOWED_ACTIONS),
        "issued_at": iso_z(issued),
        "expires_at": iso_z(expires),
        "nonce": nonce,
        "token_sha256": sha256_bytes(token.encode("ascii")),   # never the token itself
        "transport": "NONE_PAIRING_ONLY",
        "note": "A token alone reaches nothing; no transport exists in this version.",
    }
    _write_json(state.session_json, session, private=True)
    return {"session": session, "token": token}


def verify_session_token(state: State, token: str) -> dict:
    session = _read_json(state.session_json)
    if session.get("schema") != SCHEMA_SESSION:
        raise Refused("session schema drift")
    expires = parse_iso_z(session["expires_at"], "expires_at")
    if now_utc() >= expires:
        raise Refused("session expired")
    if sha256_bytes(token.encode("utf-8")) != session.get("token_sha256"):
        raise Refused("session token mismatch")
    return {"valid": True, "expires_at": session["expires_at"], "scope": session["scope"],
            "device_id": session["device_id"]}


def cmd_revoke(state: State, *, confirm_fingerprint: str) -> dict:
    if not state.home.exists():
        raise Refused("nothing to revoke: no state directory")
    device = state.load_device() if state.device_json.exists() else None
    if device is not None:
        wanted = clean_path_arg(confirm_fingerprint).lower().replace(" ", "")
        if wanted != device["device_fingerprint_sha256"]:
            raise Refused("--device-fingerprint does not match; revoke refused")
    removed: list[str] = []
    for path in (state.secure / "device-priv.pem", state.secure / "device-pub.pem",
                 state.device_json, state.request_json, state.approval_json,
                 state.receipt_json, state.session_json):
        try:
            if path.is_symlink() or path.is_file():
                path.unlink()
                removed.append(path.name)
        except OSError as exc:
            raise Refused(f"could not remove {path.name}") from exc
    try:
        if state.secure.exists():
            state.secure.rmdir()
    except OSError:
        pass
    revoked = {
        "schema": SCHEMA_REVOKED,
        "revoked": True,
        "revoked_at_utc": iso_z(now_utc()),
        "removed": removed,
        "device_fingerprint_sha256": (device or {}).get("device_fingerprint_sha256"),
        "remote_access_live": False,
    }
    _write_json(state.revoked_json, revoked)
    return revoked


def cmd_status(state: State) -> dict:
    status: dict = {
        "schema": "KHATTRI_OWNER_PAIRING_STATUS_V1",
        "tool_version": TOOL_VERSION,
        "state_home": str(state.home),
        "owner_trust_anchor_fingerprint": format_fingerprint(TRUSTED_OWNER_FINGERPRINT_SHA256),
        "contract_sha256": PINNED_CONTRACT_SHA256,
        "python": sys.version.split()[0],
        "openssl": bool(shutil.which("openssl")),
        "kill_switch": state.kill_switch(),
        "device_initialised": state.device_json.exists(),
        "request_pending": False,
        "paired": False,
        "session_present": state.session_json.exists(),
        "remote_access_live": False,
        "inbound_listener": False,
        "transport": "NONE_PAIRING_ONLY",
    }
    if state.device_json.exists():
        device = state.load_device()
        status["device_id"] = device["device_id"]
        status["device_fingerprint"] = format_fingerprint(device["device_fingerprint_sha256"])
    request = state.load_request()
    if request is not None:
        status["request_pending"] = bool(request.get("pairing_code_present")) and not request.get("consumed")
        status["request_expires_at"] = request.get("expires_at")
    receipt = state.load_receipt()
    if receipt is not None:
        status["paired"] = receipt.get("paired") is True
        status["paired_at_utc"] = receipt.get("paired_at_utc")
        status["scope"] = receipt.get("scope")
        status["allowed_actions"] = receipt.get("allowed_actions")
    return status


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bridge_pair.py",
        description="Owner-only one-time pairing for the KHATTRI SUPREME V1 laptop bridge. "
                    "Zero network, no listener, no shell, no secrets printed.")
    parser.add_argument("--home", type=Path, default=None,
                        help="state directory (default: pairing-state next to this script; keep it OUTSIDE the kit root)")
    parser.add_argument("--kit-root", type=Path, default=None,
                        help="installed kit root for STOP / PAUSE.flag / SECURITY-HALT.flag checks")
    parser.add_argument("--json", action="store_true", help="machine-readable output only")

    action = parser.add_mutually_exclusive_group()
    action.add_argument("--init", action="store_true", help="generate this laptop's device Ed25519 key")
    action.add_argument("--rotate", action="store_true", help="replace the device key (requires --confirm-device-fingerprint)")
    action.add_argument("--request", action="store_true", help="write a one-time pairing request")
    action.add_argument("--approve", action="store_true", help="Owner signs the request (needs --owner-priv)")
    action.add_argument("--confirm", action="store_true", help="verify the signature and record the pairing")
    action.add_argument("--session", action="store_true", help="mint one short-lived session credential")
    action.add_argument("--verify-session", metavar="TOKEN", help="check a session token locally")
    action.add_argument("--revoke", action="store_true", help="unpair and delete the device key")
    action.add_argument("--status", action="store_true", help="read-only state view")

    parser.add_argument("--owner-priv", type=Path, help="Owner private key (owner-priv.pem) - only OpenSSL reads it")
    parser.add_argument("--owner-pub", type=Path, help="optional Owner public key file; must equal the pinned trust anchor")
    parser.add_argument("--device-fingerprint", help="the fingerprint shown by --request / --status, typed by the Owner")
    parser.add_argument("--confirm-device-fingerprint", help="current device fingerprint, required for --rotate / --revoke")
    parser.add_argument("--approval", type=Path, help="use an approval file produced elsewhere instead of the local one")
    parser.add_argument("--ttl-seconds", type=int, default=None,
                        help=f"request TTL (default {DEFAULT_REQUEST_TTL_SECONDS}, max {MAX_REQUEST_TTL_SECONDS}) or session TTL (max {MAX_SESSION_TTL_SECONDS})")
    parser.add_argument("--dpapi", action="store_true", help="(Windows, not implemented) refuse rather than pretend")
    return parser


def _emit(args: argparse.Namespace, payload: dict) -> None:
    # One machine-readable view for humans and scripts alike; it never contains
    # key bytes, the one-time pairing code, or a path inside the Owner vault.
    print(json.dumps(payload, indent=2, sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    if sys.version_info < MINIMUM_PYTHON:
        print("BLOCKED=Python 3.11 or newer is required; nothing was generated or changed")
        return 2
    selected = [name for name in ("init", "rotate", "request", "approve", "confirm", "session", "revoke", "status")
                if getattr(args, name)]
    if args.verify_session is not None:
        selected.append("verify_session")
    if len(selected) != 1:
        parser.error("choose exactly one action")
    script_dir = Path(__file__).resolve().parent
    home = Path(clean_path_arg(args.home)) if args.home else script_dir / STATE_DIR_NAME
    kit_root = Path(clean_path_arg(args.kit_root)) if args.kit_root else None
    state = State(home, kit_root=kit_root)
    try:
        if args.init or args.rotate:
            if args.rotate and not args.confirm_device_fingerprint:
                raise Refused("--rotate requires --confirm-device-fingerprint <current fingerprint>")
            out = cmd_init(state, rotate=args.rotate,
                           confirm_fingerprint=args.confirm_device_fingerprint if args.rotate else None,
                           with_dpapi=args.dpapi)
            _emit(args, {"ok": True, "action": "rotate" if args.rotate else "init",
                         "device_id": out["device_id"],
                         "device_fingerprint": format_fingerprint(out["device_fingerprint_sha256"]),
                         "owner_trust_anchor_fingerprint": format_fingerprint(TRUSTED_OWNER_FINGERPRINT_SHA256),
                         "private_key_printed": False})
            return 0
        if args.request:
            result = cmd_request(state, ttl_seconds=args.ttl_seconds or DEFAULT_REQUEST_TTL_SECONDS,
                                 kit_root_label=str(kit_root) if kit_root else None)
            _emit(args, {"ok": True, "action": "request", **result["display"],
                         "kill_switch": state.kill_switch(),
                         "next": "Owner: run --approve --owner-priv <owner-priv.pem> --device-fingerprint <fingerprint above>"})
            return 0
        if args.approve:
            if not args.owner_priv:
                raise Refused("--approve requires --owner-priv <path to owner-priv.pem>")
            if not args.device_fingerprint:
                raise Refused("--approve requires --device-fingerprint <fingerprint shown by --request>")
            approval = cmd_approve(state, owner_priv=Path(clean_path_arg(args.owner_priv)),
                                   owner_pub=Path(clean_path_arg(args.owner_pub)) if args.owner_pub else None,
                                   confirm_fingerprint=args.device_fingerprint)
            _emit(args, {"ok": True, "action": "approve",
                         "payload_sha256": approval["payload_sha256"],
                         "expires_at": approval["payload"]["expires_at"],
                         "signature_verified_against_pinned_anchor": True,
                         "private_key_printed_or_copied": False,
                         "next": "run --confirm"})
            return 0
        if args.confirm:
            receipt = cmd_confirm(state, approval_path=Path(clean_path_arg(args.approval)) if args.approval else None)
            _emit(args, {"ok": True, "action": "confirm", **{k: receipt[k] for k in (
                "paired", "device_id", "scope", "allowed_actions", "paired_at_utc",
                "approval_expires_at_utc", "transport", "remote_access_live")}})
            return 0
        if args.session:
            result = cmd_session(state, ttl_seconds=args.ttl_seconds or DEFAULT_SESSION_TTL_SECONDS)
            _emit(args, {"ok": True, "action": "session", "token_shown_once": result["token"],
                         "expires_at": result["session"]["expires_at"], "scope": SCOPE,
                         "stored_as": "sha256 only", "transport": "NONE_PAIRING_ONLY"})
            return 0
        if args.verify_session is not None:
            _emit(args, {"ok": True, "action": "verify-session",
                         **verify_session_token(state, args.verify_session)})
            return 0
        if args.revoke:
            revoked = cmd_revoke(state, confirm_fingerprint=args.confirm_device_fingerprint or "")
            _emit(args, {"ok": True, "action": "revoke", "removed": revoked["removed"],
                         "remote_access_live": False})
            return 0
        _emit(args, {"ok": True, "action": "status", **cmd_status(state)})
        return 0
    except Refused as exc:
        _emit(args, {"ok": False, "blocked": str(exc), "remote_access_live": False})
        return 2
    except Exception as exc:  # noqa: BLE001 - never echo details that may name key paths
        _emit(args, {"ok": False, "blocked": "unexpected error: " + type(exc).__name__})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
