from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts.pillar_approval_nonce_store import FileNonceStore, NonceStoreError
from scripts.pillar_owner_approval import (
    APPROVAL_ACTION,
    APPROVAL_SCOPE,
    ENVELOPE_SCHEMA,
    PAYLOAD_SCHEMA,
    ApprovalInputError,
    canonical_payload,
    parse_approval_json,
    verify_owner_approval,
)

OPENSSL = Path("/usr/bin/openssl")
NOW = datetime(2026, 11, 30, 12, 0, 0, tzinfo=timezone.utc)


@unittest.skipUnless(OPENSSL.is_file(), "OpenSSL is required for Ed25519 integration tests")
class PillarOwnerApprovalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.private_key = self.root / "synthetic-owner-private.pem"
        self.public_key = self.root / "synthetic-owner-public.der"
        self.message_file = self.root / "approval-payload.json"
        self.signature_file = self.root / "approval-signature.bin"
        self.nonce_dir = self.root / "nonces"
        self.nonce_dir.mkdir(mode=0o700)
        os.chmod(self.nonce_dir, 0o700)
        subprocess.run(
            [str(OPENSSL), "genpkey", "-algorithm", "ED25519", "-out", str(self.private_key)],
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        os.chmod(self.private_key, 0o600)
        subprocess.run(
            [str(OPENSSL), "pkey", "-in", str(self.private_key), "-pubout", "-outform", "DER",
             "-out", str(self.public_key)],
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        self.public_der = self.public_key.read_bytes()
        os.chmod(self.public_key, 0o600)
        self.fingerprint = hashlib.sha256(self.public_der).hexdigest()
        self.payload = {
            "schema": PAYLOAD_SCHEMA,
            "pillar": "CH2",
            "action": APPROVAL_ACTION,
            "scope": APPROVAL_SCOPE,
            "target_id": "tb-s01e01-release-17",
            "artifact_sha256": "a" * 64,
            "contract_sha256": "b" * 64,
            "nonce": "c" * 64,
            "issued_at": "2026-11-30T11:59:00Z",
            "expires_at": "2026-11-30T12:03:00Z",
            "signer_fingerprint_sha256": self.fingerprint,
        }
        self.approval = self._sign(self.payload)
        self.store = FileNonceStore(self.nonce_dir)

    def tearDown(self):
        self.temp.cleanup()

    def _sign(self, payload):
        message = canonical_payload(payload)
        self.message_file.write_bytes(message)
        subprocess.run(
            [str(OPENSSL), "pkeyutl", "-sign", "-rawin", "-inkey", str(self.private_key),
             "-in", str(self.message_file), "-out", str(self.signature_file)],
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        return {
            "schema": ENVELOPE_SCHEMA,
            "payload": payload,
            "signature_b64": base64.b64encode(self.signature_file.read_bytes()).decode("ascii"),
        }

    def _verify(self, approval=None, **overrides):
        args = {
            "expected_pillar": "CH2",
            "expected_target_id": "tb-s01e01-release-17",
            "expected_artifact_sha256": "a" * 64,
            "expected_contract_sha256": "b" * 64,
            "trusted_public_key_der": self.public_der,
            "trusted_fingerprint_sha256": self.fingerprint,
            "nonce_claim": self.store.claim,
            "now": NOW,
        }
        args.update(overrides)
        return verify_owner_approval(self.approval if approval is None else approval, **args)

    def test_real_ed25519_signature_is_accepted_but_does_not_publish(self):
        result = self._verify()
        self.assertEqual(result["state"], "SIGNATURE_AND_NONCE_ACCEPTED_NOT_PUBLISHED")
        self.assertTrue(result["ok"])
        self.assertFalse(result["external_action_performed"])
        self.assertFalse(result["private_key_read_or_used"])
        self.assertEqual(list(self.nonce_dir.iterdir())[0].stat().st_mode & 0o777, 0o600)

    def test_signed_approval_is_rejected_on_replay(self):
        self.assertTrue(self._verify()["ok"])
        replay = self._verify()
        self.assertEqual(replay["reason_code"], "NONCE_REPLAY_OR_STORE_REJECTED")
        self.assertFalse(replay["external_action_performed"])

    def test_verifier_binds_pillar_target_artifact_and_contract(self):
        cases = (
            {"expected_pillar": "FACEBOOK"},
            {"expected_target_id": "different-target"},
            {"expected_artifact_sha256": "d" * 64},
            {"expected_contract_sha256": "e" * 64},
        )
        for override in cases:
            with self.subTest(override=override):
                result = self._verify(**override)
                self.assertFalse(result["ok"])
                self.assertFalse(result["external_action_performed"])
                self.assertEqual(len(list(self.nonce_dir.iterdir())), 0)

    def test_missing_or_mismatched_trust_root_holds(self):
        missing = self._verify(trusted_public_key_der=None)
        self.assertEqual(missing["reason_code"], "TRUST_ROOT_NOT_PROVISIONED")
        mismatch = self._verify(trusted_fingerprint_sha256="f" * 64)
        self.assertEqual(mismatch["reason_code"], "TRUST_ROOT_MISMATCH")
        malformed = self._verify(trusted_fingerprint_sha256=[])
        self.assertEqual(malformed["reason_code"], "TRUST_ROOT_MISMATCH")
        self.assertEqual(len(list(self.nonce_dir.iterdir())), 0)

    def test_invalid_signature_and_expired_approval_hold_without_claim(self):
        wrong_signature = dict(self.approval)
        signature = bytearray(base64.b64decode(wrong_signature["signature_b64"]))
        signature[0] ^= 1
        wrong_signature["signature_b64"] = base64.b64encode(signature).decode("ascii")
        self.assertEqual(self._verify(wrong_signature)["reason_code"],
                         "SIGNATURE_INVALID_OR_CRYPTO_PROVIDER_UNAVAILABLE")
        self.assertEqual(self._verify(now=NOW + timedelta(minutes=5))["reason_code"],
                         "APPROVAL_EXPIRED_OR_OUTSIDE_WINDOW")
        self.assertEqual(len(list(self.nonce_dir.iterdir())), 0)

    def test_ch1_trading_and_unknown_pillars_are_out_of_scope(self):
        for pillar in ("CH1", "TRADING", "UNKNOWN", []):
            with self.subTest(pillar=pillar):
                result = self._verify(expected_pillar=pillar)
                self.assertEqual(result["reason_code"], "PILLAR_OUT_OF_SCOPE")
                self.assertFalse(result["external_action_performed"])

    def test_cli_verifies_real_signature_then_rejects_replay(self):
        current = datetime.now(timezone.utc).replace(microsecond=0)
        payload = dict(self.payload)
        payload["issued_at"] = current.strftime("%Y-%m-%dT%H:%M:%SZ")
        payload["expires_at"] = (current + timedelta(seconds=120)).strftime("%Y-%m-%dT%H:%M:%SZ")
        approval = self._sign(payload)
        approval_file = self.root / "approval.json"
        approval_file.write_text(json.dumps(approval, separators=(",", ":")), encoding="utf-8")
        os.chmod(approval_file, 0o600)
        command = [
            sys.executable,
            "scripts/pillar_owner_approval_cli.py",
            "verify",
            "--pillar", "CH2",
            "--target-id", payload["target_id"],
            "--artifact-sha256", payload["artifact_sha256"],
            "--contract-sha256", payload["contract_sha256"],
            "--approval-file", str(approval_file),
            "--trusted-public-key-der", str(self.public_key),
            "--trusted-fingerprint-sha256", self.fingerprint,
            "--nonce-directory", str(self.nonce_dir),
        ]
        first = subprocess.run(command, capture_output=True, text=True, timeout=15)
        self.assertEqual(first.returncode, 0, first.stderr)
        first_result = json.loads(first.stdout)
        self.assertTrue(first_result["ok"])
        self.assertFalse(first_result["external_action_performed"])
        second = subprocess.run(command, capture_output=True, text=True, timeout=15)
        self.assertEqual(second.returncode, 2)
        self.assertEqual(json.loads(second.stdout)["reason_code"], "NONCE_REPLAY_OR_STORE_REJECTED")

    def test_cli_prepare_assemble_and_verify_full_offline_flow(self):
        cli = [sys.executable, "scripts/pillar_owner_approval_cli.py"]
        target_id = "offline-flow-release-01"
        artifact_hash = "1" * 64
        contract_hash = "2" * 64
        prepared = subprocess.run(
            cli + [
                "prepare", "--pillar", "CH3", "--target-id", target_id,
                "--artifact-sha256", artifact_hash, "--contract-sha256", contract_hash,
                "--trusted-fingerprint-sha256", self.fingerprint,
            ],
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(prepared.returncode, 0, prepared.stderr.decode("utf-8", "replace"))
        payload = json.loads(prepared.stdout)
        self.assertEqual(payload["pillar"], "CH3")
        self.assertNotIn("signature", payload)
        payload_file = self.root / "offline-payload.json"
        payload_file.write_bytes(prepared.stdout)
        os.chmod(payload_file, 0o600)
        signature_file = self.root / "offline-signature.bin"
        subprocess.run(
            [str(OPENSSL), "pkeyutl", "-sign", "-rawin", "-inkey", str(self.private_key),
             "-in", str(payload_file), "-out", str(signature_file)],
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        os.chmod(signature_file, 0o600)
        assembled = subprocess.run(
            cli + ["assemble", "--payload-file", str(payload_file), "--signature-file", str(signature_file)],
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(assembled.returncode, 0, assembled.stderr.decode("utf-8", "replace"))
        approval_file = self.root / "offline-approval.json"
        approval_file.write_bytes(assembled.stdout)
        os.chmod(approval_file, 0o600)
        verified = subprocess.run(
            cli + [
                "verify", "--pillar", "CH3", "--target-id", target_id,
                "--artifact-sha256", artifact_hash, "--contract-sha256", contract_hash,
                "--approval-file", str(approval_file),
                "--trusted-public-key-der", str(self.public_key),
                "--trusted-fingerprint-sha256", self.fingerprint,
                "--nonce-directory", str(self.nonce_dir),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(verified.returncode, 0, verified.stderr)
        result = json.loads(verified.stdout)
        self.assertEqual(result["state"], "SIGNATURE_AND_NONCE_ACCEPTED_NOT_PUBLISHED")
        self.assertFalse(result["external_action_performed"])
        self.assertFalse(result["private_key_read_or_used"])

    def test_missing_durable_nonce_claim_holds(self):
        result = self._verify(nonce_claim=None)
        self.assertEqual(result["reason_code"], "DURABLE_NONCE_STORE_REQUIRED")
        self.assertFalse(result["external_action_performed"])

    def test_duplicate_json_keys_and_ambiguous_envelopes_are_rejected(self):
        with self.assertRaises(ApprovalInputError):
            parse_approval_json(b'{"schema":"one","schema":"two"}')
        with self.assertRaises(ApprovalInputError):
            parse_approval_json(b"[]")
        duplicate_payload = dict(self.payload)
        duplicate_payload["extra"] = "unexpected"
        with self.assertRaises(ApprovalInputError):
            canonical_payload(duplicate_payload)
        self.assertEqual(self._verify({"schema": ENVELOPE_SCHEMA, "payload": self.payload})["reason_code"],
                         "ENVELOPE_SCHEMA_INVALID")

    def test_invalid_envelope_does_not_consume_nonce(self):
        invalid = dict(self.approval)
        invalid["extra"] = "ignored is not allowed"
        self.assertEqual(self._verify(invalid)["reason_code"], "ENVELOPE_SCHEMA_INVALID")
        self.assertTrue(self._verify()["ok"])


class FileNonceStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.directory = self.root / "nonces"
        self.directory.mkdir(mode=0o700)
        os.chmod(self.directory, 0o700)
        self.store = FileNonceStore(self.directory)

    def tearDown(self):
        self.temp.cleanup()

    def test_claim_is_atomic_durable_and_partitioned_by_pillar(self):
        nonce = "1" * 64
        self.assertTrue(self.store.claim("CH2", nonce, "2026-11-30T12:03:00Z"))
        self.assertFalse(self.store.claim("CH2", nonce, "2026-11-30T12:03:00Z"))
        self.assertTrue(self.store.claim("FACEBOOK", nonce, "2026-11-30T12:03:00Z"))
        self.assertEqual(len(list(self.directory.iterdir())), 2)
        for marker in self.directory.iterdir():
            self.assertTrue(marker.is_file())
            self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
            self.assertNotIn(nonce, marker.name)

    def test_concurrent_claims_have_exactly_one_winner(self):
        nonce = "2" * 64
        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(
                lambda _index: self.store.claim("INSTAGRAM", nonce, "2026-11-30T12:03:00Z"),
                range(24),
            ))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 23)
        self.assertEqual(len(list(self.directory.iterdir())), 1)

    def test_unsafe_directory_traversal_and_symlinks_are_rejected(self):
        public = self.root / "public"
        public.mkdir(mode=0o755)
        os.chmod(public, 0o755)
        with self.assertRaises(NonceStoreError):
            FileNonceStore(public).claim("CH2", "3" * 64, "2026-11-30T12:03:00Z")
        linked = self.root / "nonces-link"
        linked.symlink_to(self.directory, target_is_directory=True)
        with self.assertRaises(NonceStoreError):
            FileNonceStore(linked).claim("CH2", "4" * 64, "2026-11-30T12:03:00Z")
        with self.assertRaises(NonceStoreError):
            FileNonceStore(self.root / "missing" / ".." / "nonces").claim(
                "CH2", "5" * 64, "2026-11-30T12:03:00Z")
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_invalid_pillar_nonce_or_expiry_is_rejected(self):
        for pillar, nonce, expiry in (
            ("CH1", "6" * 64, "2026-11-30T12:03:00Z"),
            ("CH2", "ABC", "2026-11-30T12:03:00Z"),
            ("CH2", "7" * 64, "not-a-date"),
            ("TRADING", "8" * 64, "2026-11-30T12:03:00Z"),
        ):
            with self.subTest(pillar=pillar, nonce=nonce):
                with self.assertRaises(NonceStoreError):
                    self.store.claim(pillar, nonce, expiry)
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_sync_failure_holds_and_leaves_nonce_claimed(self):
        nonce = "9" * 64
        with patch("scripts.pillar_approval_nonce_store.os.fsync", side_effect=OSError("synthetic sync failure")):
            with self.assertRaises(NonceStoreError):
                self.store.claim("CH3", nonce, "2026-11-30T12:03:00Z")
        self.assertFalse(self.store.claim("CH3", nonce, "2026-11-30T12:03:00Z"))

    def test_existing_symlink_is_treated_as_already_claimed(self):
        nonce = "a" * 64
        opaque = hashlib.sha256(bytes.fromhex(nonce)).hexdigest()
        target = self.root / "target"
        target.write_text("synthetic marker target", encoding="utf-8")
        marker = self.directory / f"ch2-{opaque}.claim"
        marker.symlink_to(target)
        self.assertFalse(self.store.claim("CH2", nonce, "2026-11-30T12:03:00Z"))
        self.assertEqual(target.read_text(encoding="utf-8"), "synthetic marker target")


if __name__ == "__main__":
    unittest.main()
