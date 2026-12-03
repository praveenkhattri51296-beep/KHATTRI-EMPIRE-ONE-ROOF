#!/usr/bin/env python3
"""Prepare, assemble, or verify one offline Ed25519 non-CH1 approval.

This tool never opens a private key, performs a channel action, or treats a
public key supplied by the approval as trusted. The owner public key and its
fingerprint must come from an independently confirmed trust record; the
fingerprint is a separate argument. Local files must be owner-private. The
nonce store is a single-host prototype, not a production multi-host service.
"""
from __future__ import annotations

import argparse
import base64
import json
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from autopilot.secret_vault import VaultError, read_private_file  # noqa: E402
from scripts.pillar_approval_nonce_store import FileNonceStore, NonceStoreError  # noqa: E402
from scripts.pillar_owner_approval import (  # noqa: E402
    APPROVABLE_PILLARS,
    ENVELOPE_SCHEMA,
    PAYLOAD_SCHEMA,
    ApprovalInputError,
    canonical_payload,
    parse_approval_json,
    verify_owner_approval,
)


def _report(result: dict[str, Any]) -> None:
    print(json.dumps(result, sort_keys=True))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Offline owner-approval tooling; verification only")
    commands = parser.add_subparsers(dest="command", required=True)

    prepare = commands.add_parser("prepare", help="emit a short-lived, unsigned, one-artifact payload")
    prepare.add_argument("--pillar", required=True, choices=sorted(APPROVABLE_PILLARS))
    prepare.add_argument("--target-id", required=True)
    prepare.add_argument("--artifact-sha256", required=True)
    prepare.add_argument("--contract-sha256", required=True)
    prepare.add_argument("--trusted-fingerprint-sha256", required=True)
    prepare.add_argument("--lifetime-seconds", type=int, default=180)

    assemble = commands.add_parser("assemble", help="wrap a signed canonical payload in an approval envelope")
    assemble.add_argument("--payload-file", required=True)
    assemble.add_argument("--signature-file", required=True)

    verify = commands.add_parser("verify", help="verify signature, pin, bindings, freshness and one-time nonce")
    verify.add_argument("--pillar", required=True, choices=sorted(APPROVABLE_PILLARS))
    verify.add_argument("--target-id", required=True)
    verify.add_argument("--artifact-sha256", required=True)
    verify.add_argument("--contract-sha256", required=True)
    verify.add_argument("--approval-file", required=True)
    verify.add_argument("--trusted-public-key-der", required=True)
    verify.add_argument("--trusted-fingerprint-sha256", required=True)
    verify.add_argument("--nonce-directory", required=True)
    return parser


def _prepare(args: argparse.Namespace) -> int:
    if type(args.lifetime_seconds) is not int or not 1 <= args.lifetime_seconds <= 300:
        _report({
            "ok": False,
            "state": "HOLD",
            "reason_code": "APPROVAL_LIFETIME_OUT_OF_RANGE",
            "external_action_performed": False,
            "private_key_read_or_used": False,
        })
        return 2
    issued = datetime.now(timezone.utc).replace(microsecond=0)
    expires = issued + timedelta(seconds=args.lifetime_seconds)
    payload = {
        "schema": PAYLOAD_SCHEMA,
        "pillar": args.pillar,
        "action": "APPROVE_RELEASE",
        "scope": "SINGLE_ARTIFACT_RELEASE_APPROVAL",
        "target_id": args.target_id,
        "artifact_sha256": args.artifact_sha256,
        "contract_sha256": args.contract_sha256,
        "nonce": secrets.token_hex(32),
        "issued_at": issued.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "signer_fingerprint_sha256": args.trusted_fingerprint_sha256,
    }
    try:
        sys.stdout.buffer.write(canonical_payload(payload))
        sys.stdout.buffer.flush()
    except (ApprovalInputError, OSError):
        _report({
            "ok": False,
            "state": "HOLD",
            "reason_code": "APPROVAL_PAYLOAD_INVALID_OR_OUTPUT_FAILED",
            "external_action_performed": False,
            "private_key_read_or_used": False,
        })
        return 2
    return 0


def _assemble(args: argparse.Namespace) -> int:
    try:
        raw_payload = read_private_file(Path(args.payload_file), max_bytes=16 * 1024)
        raw_signature = read_private_file(Path(args.signature_file), max_bytes=64)
        payload = parse_approval_json(raw_payload)
        canonical = canonical_payload(payload)
        if raw_payload != canonical or len(raw_signature) != 64:
            raise ApprovalInputError("payload must be canonical and signature must be 64 bytes")
        envelope = {
            "schema": ENVELOPE_SCHEMA,
            "payload": payload,
            "signature_b64": base64.b64encode(raw_signature).decode("ascii"),
        }
        sys.stdout.buffer.write(
            json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode("ascii")
        )
        sys.stdout.buffer.flush()
        return 0
    except (ApprovalInputError, VaultError, OSError):
        _report({
            "ok": False,
            "state": "HOLD",
            "reason_code": "SIGNED_PAYLOAD_OR_SIGNATURE_INPUT_INVALID",
            "external_action_performed": False,
            "private_key_read_or_used": False,
        })
        return 2


def _verify(args: argparse.Namespace) -> int:
    try:
        approval_bytes = read_private_file(Path(args.approval_file), max_bytes=16 * 1024)
        public_key_der = read_private_file(Path(args.trusted_public_key_der), max_bytes=1024)
        approval = parse_approval_json(approval_bytes)
        store = FileNonceStore(Path(args.nonce_directory))
        result = verify_owner_approval(
            approval,
            expected_pillar=args.pillar,
            expected_target_id=args.target_id,
            expected_artifact_sha256=args.artifact_sha256,
            expected_contract_sha256=args.contract_sha256,
            trusted_public_key_der=public_key_der,
            trusted_fingerprint_sha256=args.trusted_fingerprint_sha256,
            nonce_claim=store.claim,
        )
    except ApprovalInputError:
        result = {
            "ok": False,
            "state": "HOLD",
            "reason_code": "ENVELOPE_INVALID",
            "pillar": args.pillar,
            "external_action_performed": False,
            "private_key_read_or_used": False,
        }
    except (VaultError, NonceStoreError, OSError, ValueError):
        result = {
            "ok": False,
            "state": "HOLD",
            "reason_code": "LOCAL_APPROVAL_INPUT_OR_NONCE_STORE_UNAVAILABLE",
            "pillar": args.pillar,
            "external_action_performed": False,
            "private_key_read_or_used": False,
        }
    _report(result)
    return 0 if result.get("ok") is True else 2


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "prepare":
        return _prepare(args)
    if args.command == "assemble":
        return _assemble(args)
    return _verify(args)


if __name__ == "__main__":
    raise SystemExit(main())
