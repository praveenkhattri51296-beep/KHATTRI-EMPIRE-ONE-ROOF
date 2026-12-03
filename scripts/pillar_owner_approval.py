#!/usr/bin/env python3
"""Fail-closed Ed25519 verifier for one-artifact, non-CH1 owner approvals.

This module verifies detached public-key signatures only. It never signs,
loads a private key, reads credentials, accesses Drive, or publishes. A valid
signature is necessary but not sufficient for any channel action: callers must
also supply an atomic durable nonce-consumer and keep the channel's existing
rights, owner, quality, account-binding, and publisher gates in force.

Trust fingerprints must come from an independently confirmed owner trust
source. A key or fingerprint carried by the approval itself is never authority.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from autopilot.secret_vault import VaultError, _trusted_openssl_fd

ENVELOPE_SCHEMA = "PILLAR_OWNER_APPROVAL_V1"
PAYLOAD_SCHEMA = "PILLAR_OWNER_APPROVAL_PAYLOAD_V1"
APPROVABLE_PILLARS = frozenset({"CH2", "FACEBOOK", "INSTAGRAM", "CH3"})
APPROVAL_ACTION = "APPROVE_RELEASE"
APPROVAL_SCOPE = "SINGLE_ARTIFACT_RELEASE_APPROVAL"
MAX_APPROVAL_AGE_SECONDS = 300
MAX_ENVELOPE_BYTES = 16 * 1024
ED25519_SPKI_HEADER = bytes.fromhex("302a300506032b6570032100")
HEX64 = re.compile(r"^[a-f0-9]{64}$")
TARGET_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
UTC_SECONDS = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
PAYLOAD_FIELDS = frozenset({
    "schema", "pillar", "action", "scope", "target_id", "artifact_sha256",
    "contract_sha256", "nonce", "issued_at", "expires_at", "signer_fingerprint_sha256",
})


class ApprovalInputError(ValueError):
    """An approval envelope is ambiguous or outside the exact supported schema."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ApprovalInputError("duplicate JSON key")
        result[key] = value
    return result


def parse_approval_json(raw: bytes) -> dict[str, Any]:
    """Parse one bounded JSON envelope, rejecting duplicate keys and constants."""
    if type(raw) is not bytes or not raw or len(raw) > MAX_ENVELOPE_BYTES:
        raise ApprovalInputError("approval envelope size is invalid")
    try:
        value = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=lambda _value: (_ for _ in ()).throw(ApprovalInputError("invalid JSON number")),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ApprovalInputError("approval envelope is invalid") from exc
    if type(value) is not dict:
        raise ApprovalInputError("approval envelope must be an object")
    return value


def canonical_payload(payload: Any) -> bytes:
    """Canonicalize the restricted ASCII-only payload; reject non-JCS inputs.

    All schema fields are strings with ASCII-only alphabets and no numeric
    values. Sorted compact JSON therefore has the same representation as JCS
    for this deliberately restricted payload domain.
    """
    if type(payload) is not dict or set(payload) != PAYLOAD_FIELDS:
        raise ApprovalInputError("payload schema is invalid")
    if any(type(value) is not str or not value.isascii() for value in payload.values()):
        raise ApprovalInputError("payload values must be ASCII strings")
    if payload.get("schema") != PAYLOAD_SCHEMA:
        raise ApprovalInputError("payload schema is invalid")
    if payload.get("pillar") not in APPROVABLE_PILLARS:
        raise ApprovalInputError("pillar is outside the managed non-CH1 scope")
    if payload.get("action") != APPROVAL_ACTION or payload.get("scope") != APPROVAL_SCOPE:
        raise ApprovalInputError("approval action or scope is invalid")
    if not TARGET_ID.fullmatch(payload.get("target_id", "")):
        raise ApprovalInputError("target binding is invalid")
    for field in ("artifact_sha256", "contract_sha256", "nonce", "signer_fingerprint_sha256"):
        if not HEX64.fullmatch(payload.get(field, "")):
            raise ApprovalInputError("digest, nonce, or signer pin is invalid")
    for field in ("issued_at", "expires_at"):
        if not UTC_SECONDS.fullmatch(payload.get(field, "")):
            raise ApprovalInputError("approval time is invalid")
        try:
            datetime.strptime(payload[field], "%Y-%m-%dT%H:%M:%SZ")
        except ValueError as exc:
            raise ApprovalInputError("approval time is invalid") from exc
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return encoded.encode("ascii")


def _parse_time(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _verify_ed25519(public_key_der: bytes, message: bytes, signature: bytes) -> bool:
    """Verify using the repository's root-owned OpenSSL descriptor helper."""
    if (
        type(public_key_der) is not bytes
        or len(public_key_der) != len(ED25519_SPKI_HEADER) + 32
        or not public_key_der.startswith(ED25519_SPKI_HEADER)
        or type(message) is not bytes
        or len(message) > MAX_ENVELOPE_BYTES
        or type(signature) is not bytes
        or len(signature) != 64
    ):
        return False
    executable_fd = -1
    try:
        executable_fd = _trusted_openssl_fd()
        with tempfile.TemporaryDirectory(prefix="pillar-owner-approval-") as temporary:
            root = Path(temporary)
            public_path = root / "owner-public.der"
            message_path = root / "approval-payload.json"
            signature_path = root / "approval-signature.bin"
            public_path.write_bytes(public_key_der)
            message_path.write_bytes(message)
            signature_path.write_bytes(signature)
            result = subprocess.run(
                [
                    f"/proc/self/fd/{executable_fd}", "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
                    "-inkey", str(public_path), "-rawin", "-in", str(message_path),
                    "-sigfile", str(signature_path),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                pass_fds=(executable_fd,),
                env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "LANG": "C"},
                timeout=10,
                check=False,
            )
    except (OSError, subprocess.SubprocessError, ValueError, VaultError):
        return False
    finally:
        if executable_fd >= 0:
            os.close(executable_fd)
    return result.returncode == 0


def _hold(reason_code: str, pillar: str | None = None) -> dict[str, Any]:
    return {
        "ok": False,
        "state": "HOLD",
        "reason_code": reason_code,
        "pillar": pillar if pillar in APPROVABLE_PILLARS else None,
        "external_action_performed": False,
        "private_key_read_or_used": False,
    }


def verify_owner_approval(
    approval: Any,
    *,
    expected_pillar: str,
    expected_target_id: str,
    expected_artifact_sha256: str,
    expected_contract_sha256: str,
    trusted_public_key_der: bytes | None,
    trusted_fingerprint_sha256: str | None,
    nonce_claim: Callable[[str, str, str], bool] | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Verify one exact approval; a durable atomic nonce store is mandatory.

    ``nonce_claim(pillar, nonce, expires_at)`` must atomically claim a new
    nonce in durable owner-controlled storage and return literal ``True`` only
    for the first claim. This repository does not supply or provision that
    runtime store; without it the verifier holds. The caller also supplies the
    independently pinned public key and fingerprint for this one pillar.
    """
    if type(expected_pillar) is not str or expected_pillar not in APPROVABLE_PILLARS:
        return _hold("PILLAR_OUT_OF_SCOPE")
    if nonce_claim is None or not callable(nonce_claim):
        return _hold("DURABLE_NONCE_STORE_REQUIRED", expected_pillar)
    if trusted_public_key_der is None or trusted_fingerprint_sha256 is None:
        return _hold("TRUST_ROOT_NOT_PROVISIONED", expected_pillar)
    if (
        type(trusted_fingerprint_sha256) is not str
        or not HEX64.fullmatch(trusted_fingerprint_sha256)
        or type(trusted_public_key_der) is not bytes
        or len(trusted_public_key_der) != len(ED25519_SPKI_HEADER) + 32
        or not trusted_public_key_der.startswith(ED25519_SPKI_HEADER)
        or not hmac.compare_digest(
            hashlib.sha256(trusted_public_key_der).hexdigest(), trusted_fingerprint_sha256
        )
    ):
        return _hold("TRUST_ROOT_MISMATCH", expected_pillar)
    if (
        type(expected_target_id) is not str
        or type(expected_artifact_sha256) is not str
        or type(expected_contract_sha256) is not str
        or not TARGET_ID.fullmatch(expected_target_id)
        or not HEX64.fullmatch(expected_artifact_sha256)
        or not HEX64.fullmatch(expected_contract_sha256)
    ):
        return _hold("EXPECTED_BINDING_INVALID", expected_pillar)
    if now is None:
        now = datetime.now(timezone.utc)
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        return _hold("CLOCK_UNCONFIRMED", expected_pillar)
    now = now.astimezone(timezone.utc)

    if type(approval) is not dict or set(approval) != {"schema", "payload", "signature_b64"}:
        return _hold("ENVELOPE_SCHEMA_INVALID", expected_pillar)
    if approval.get("schema") != ENVELOPE_SCHEMA:
        return _hold("ENVELOPE_SCHEMA_INVALID", expected_pillar)
    payload = approval.get("payload")
    try:
        message = canonical_payload(payload)
    except ApprovalInputError:
        return _hold("PAYLOAD_INVALID", expected_pillar)
    expected_fields = {
        "pillar": expected_pillar,
        "action": APPROVAL_ACTION,
        "scope": APPROVAL_SCOPE,
        "target_id": expected_target_id,
        "artifact_sha256": expected_artifact_sha256,
        "contract_sha256": expected_contract_sha256,
        "signer_fingerprint_sha256": trusted_fingerprint_sha256,
    }
    if any(payload.get(field) != value for field, value in expected_fields.items()):
        return _hold("APPROVAL_BINDING_MISMATCH", expected_pillar)

    try:
        current = now
        issued = _parse_time(payload["issued_at"])
        expires = _parse_time(payload["expires_at"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return _hold("APPROVAL_TIME_INVALID", expected_pillar)
    lifetime = (expires - issued).total_seconds()
    age = (current - issued).total_seconds()
    if lifetime <= 0 or lifetime > MAX_APPROVAL_AGE_SECONDS or age < 0 or age > MAX_APPROVAL_AGE_SECONDS or current >= expires:
        return _hold("APPROVAL_EXPIRED_OR_OUTSIDE_WINDOW", expected_pillar)

    encoded_signature = approval.get("signature_b64")
    if type(encoded_signature) is not str or len(encoded_signature) > 128:
        return _hold("SIGNATURE_ENCODING_INVALID", expected_pillar)
    try:
        signature = base64.b64decode(encoded_signature, validate=True)
    except (ValueError, binascii.Error):
        return _hold("SIGNATURE_ENCODING_INVALID", expected_pillar)
    if not _verify_ed25519(trusted_public_key_der, message, signature):
        return _hold("SIGNATURE_INVALID_OR_CRYPTO_PROVIDER_UNAVAILABLE", expected_pillar)

    try:
        claimed = nonce_claim(expected_pillar, payload["nonce"], payload["expires_at"])
    except Exception:
        return _hold("DURABLE_NONCE_STORE_UNAVAILABLE", expected_pillar)
    if type(claimed) is not bool or claimed is not True:
        return _hold("NONCE_REPLAY_OR_STORE_REJECTED", expected_pillar)
    return {
        "ok": True,
        "state": "SIGNATURE_AND_NONCE_ACCEPTED_NOT_PUBLISHED",
        "reason_code": None,
        "pillar": expected_pillar,
        "action": APPROVAL_ACTION,
        "external_action_performed": False,
        "private_key_read_or_used": False,
    }
