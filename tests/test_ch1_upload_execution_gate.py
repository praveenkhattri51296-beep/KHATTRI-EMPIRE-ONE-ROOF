"""Fail-closed tests for the CH1 upload execution gate.

The gate is the only thing that may ever authorize a real CH1 upload. These
tests prove, offline and with no network access, that:

* every missing input leaves the gate closed (default-off),
* OAuth material is read only from a private vault outside Git and off-cloud,
* the least-privilege scope firewall still rejects Gmail/Drive/delete scopes,
* Owner consent is never reimplemented here but delegated to the single CH1
  authority, and an unauthorized consent keeps the whole gate closed.

No test performs a network call, an upload, a deletion or a wipe.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import main

ROOT = Path(__file__).resolve().parents[1]
SLOT = "S04_NEW"
CHANNEL_ID = "UCuy4vdFV3fHUmbhXCKmSHtg"
PRIVATE = "https://www.googleapis.com/auth/youtube.upload"
READONLY = "https://www.googleapis.com/auth/youtube.readonly"


def _openssl() -> str | None:
    return shutil.which("openssl")


def _slot(root: Path = ROOT) -> dict:
    schedule = json.loads((root / "config/ch1-youtube-launch-schedule.json").read_text())
    return next(s for s in schedule["slots"] if s["slot_id"] == SLOT)


def _consent_document(*, now: datetime | None = None, **overrides) -> dict:
    slot = _slot()
    current = now or datetime.now(timezone.utc)
    document = {
        "authorization_id": "OWNER-TEST-UPLOAD-GATE-001",
        "owner_id": "praveenkhattri51296-beep",
        "channel_id": CHANNEL_ID,
        "slot_ids": [SLOT],
        "not_before_utc": current.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at_utc": (current + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "max_uploads": 1,
        "per_slot_sha256": {SLOT: slot["sha256"]},
        "per_slot_thumbnail_sha256": {SLOT: slot["v3_thumbnail"]["sha256"]},
        "trading_finance_access": False,
        "delete_authorized": False,
        "wipe_authorized": False,
        "cross_pillar_assets": False,
    }
    document.update(overrides)
    return document


class _SignedOwner:
    """A throwaway Owner keypair plus a signed consent, all in a temp dir."""

    def __init__(self, directory: Path, document: dict | None = None):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.private_key = directory / "owner-priv.pem"
        self.public_key = directory / "owner-pub.pem"
        self.consent = directory / "consent.json"
        self.signature = directory / "consent.sig"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(self.private_key)],
                       check=True, capture_output=True)
        subprocess.run(["openssl", "pkey", "-in", str(self.private_key), "-pubout", "-out", str(self.public_key)],
                       check=True, capture_output=True)
        self.sign(document or _consent_document())

    def sign(self, document: dict) -> None:
        self.consent.write_text(json.dumps(document, indent=2), encoding="utf-8")
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(self.private_key),
                        "-rawin", "-in", str(self.consent), "-out", str(self.signature)],
                       check=True, capture_output=True)


def _write_session(vault: Path, scope: str = f"{PRIVATE} {READONLY}") -> None:
    vault.mkdir(parents=True, exist_ok=True)
    (vault / main.OAUTH_TOKEN_FILENAME).write_text(json.dumps({
        "client_id": "test-client.apps.googleusercontent.com",
        "client_secret": "test-secret",
        "refresh_token": "test-refresh",
        "scope": scope,
    }), encoding="utf-8")


@unittest.skipIf(_openssl() is None, "openssl binary is required for Ed25519 consent proofs")
class UploadExecutionGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.owner = _SignedOwner(self.tmp / "owner")
        self.vault = self.tmp / "private-vault"
        _write_session(self.vault)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _gate(self, **overrides):
        arguments = dict(
            slot_id=SLOT,
            vault=self.vault,
            consent_path=self.owner.consent,
            owner_pubkey_path=self.owner.public_key,
            consent_signature_path=self.owner.signature,
        )
        arguments.update(overrides)
        return main.build_upload_execution_gate(ROOT, **arguments)

    def test_closed_by_default_when_no_consent_is_supplied(self) -> None:
        report = main.build_upload_execution_gate(ROOT, slot_id=SLOT)
        self.assertFalse(report["upload_authorized"])
        self.assertFalse(report["upload_executed"])
        self.assertFalse(report["network_call_executed"])
        self.assertEqual(report["state"], "BLOCKED_CONSENT")
        self.assertIn("owner_consent_not_supplied", report["failures"])

    def test_authorizes_only_when_every_proof_holds(self) -> None:
        report = self._gate()
        self.assertTrue(report["upload_authorized"], report["failures"])
        self.assertEqual(report["state"], "READY_FOR_OWNER_LAPTOP_EXECUTION")
        self.assertFalse(report["network_call_executed"])
        self.assertFalse(report["upload_executed"])
        self.assertFalse(report["delete_capable"])
        self.assertFalse(report["wipe_capable"])
        self.assertFalse(report["public_publish_possible"])
        self.assertEqual(report["privacy"], "private")
        self.assertFalse(report["oauth_secret_material_exposed"])

    def test_missing_oauth_session_keeps_gate_closed(self) -> None:
        empty = self.tmp / "empty-vault"
        empty.mkdir()
        report = self._gate(vault=empty)
        self.assertFalse(report["upload_authorized"])
        self.assertEqual(report["state"], "BLOCKED_OAUTH_VAULT")
        self.assertIn("oauth_session_missing_in_private_vault", report["failures"])

    def test_vault_inside_repository_is_rejected(self) -> None:
        inside = ROOT / ".upload-gate-test-vault"
        try:
            _write_session(inside)
            report = self._gate(vault=inside)
            self.assertFalse(report["upload_authorized"])
            self.assertIn("vault_inside_repository_rejected", report["failures"])
        finally:
            shutil.rmtree(inside, ignore_errors=True)

    def test_vault_inside_synced_folder_is_rejected(self) -> None:
        for folder in ("Google Drive", "Dropbox", "OneDrive"):
            with self.subTest(folder=folder):
                synced = self.tmp / "My Google Drive" / folder / "private-vault"
                _write_session(synced)
                report = self._gate(vault=synced)
                self.assertFalse(report["upload_authorized"])
                self.assertEqual(report["state"], "BLOCKED_OAUTH_VAULT")
                self.assertTrue(any("vault_inside_synced_folder_rejected" in f
                                    for f in report["failures"]), report["failures"])

    def test_personal_or_delete_oauth_scopes_are_rejected(self) -> None:
        for scope in (
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/drive",
            "https://www.googleapis.com/auth/youtube.force-ssl",
            "https://www.googleapis.com/auth/youtube",
        ):
            with self.subTest(scope=scope):
                victim = self.tmp / ("vault-" + hashlib.sha256(scope.encode()).hexdigest()[:8])
                _write_session(victim, scope=scope)
                report = self._gate(vault=victim)
                self.assertFalse(report["upload_authorized"])
                self.assertEqual(report["state"], "BLOCKED_OAUTH_VAULT")
                self.assertTrue(any("oauth_session_scope_firewall_blocked" in f
                                    for f in report["failures"]), report["failures"])

    def test_forged_signature_keeps_gate_closed(self) -> None:
        attacker = _SignedOwner(self.tmp / "attacker", _consent_document())
        report = self._gate(consent_signature_path=attacker.signature)
        self.assertFalse(report["upload_authorized"])
        self.assertEqual(report["state"], "BLOCKED_CONSENT")
        self.assertIn("ed25519_signature_mismatch", report["failures"])

    def test_delete_authorization_can_never_be_granted(self) -> None:
        self.owner.sign(_consent_document(delete_authorized=True))
        report = self._gate()
        self.assertFalse(report["upload_authorized"])
        self.assertIn("consent_delete_forbidden", report["failures"])

    def test_wipe_authorization_can_never_be_granted(self) -> None:
        self.owner.sign(_consent_document(wipe_authorized=True))
        report = self._gate()
        self.assertFalse(report["upload_authorized"])
        self.assertIn("consent_wipe_forbidden", report["failures"])

    def test_expired_consent_keeps_gate_closed(self) -> None:
        past = datetime.now(timezone.utc) - timedelta(days=1)
        self.owner.sign(_consent_document(
            not_before_utc=past.strftime("%Y-%m-%dT%H:%M:%SZ"),
            expires_at_utc=(past + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        ))
        report = self._gate()
        self.assertFalse(report["upload_authorized"])
        self.assertIn("consent_expired", report["failures"])

    def test_consent_can_never_unlock_a_different_slot(self) -> None:
        report = self._gate(slot_id="S05_NEW")
        self.assertFalse(report["upload_authorized"])
        self.assertIn("consent_slot_not_authorized", report["failures"])

    def test_asset_hash_must_match_the_locked_schedule(self) -> None:
        asset = self.tmp / "video.mp4"
        asset.write_bytes(b"not the real master")
        thumbnail = self.tmp / "thumb.png"
        thumbnail.write_bytes(b"not the real thumbnail")
        report = self._gate(asset_path=asset, thumbnail_path=thumbnail)
        self.assertFalse(report["upload_authorized"])
        self.assertEqual(report["state"], "BLOCKED_ASSETS")
        self.assertIn("asset_hash_mismatch", report["failures"])
        self.assertIn("thumbnail_hash_mismatch", report["failures"])

    def test_matching_asset_hashes_are_hash_bound(self) -> None:
        asset = self.tmp / "video.mp4"
        asset.write_bytes(b"real master bytes")
        thumbnail = self.tmp / "thumb.png"
        thumbnail.write_bytes(b"real thumbnail bytes")
        document = _consent_document()
        document["per_slot_sha256"][SLOT] = hashlib.sha256(asset.read_bytes()).hexdigest()
        document["per_slot_thumbnail_sha256"][SLOT] = hashlib.sha256(thumbnail.read_bytes()).hexdigest()
        # The consent hashes must also agree with the locked schedule, so this
        # test proves the binding fails closed rather than trusting the consent.
        self.owner.sign(document)
        report = self._gate(asset_path=asset, thumbnail_path=thumbnail)
        self.assertFalse(report["upload_authorized"], report["failures"])
        self.assertTrue(any("differs_from_locked_schedule" in f for f in report["failures"]),
                        report["failures"])

    def test_report_never_leaks_secret_material(self) -> None:
        report = json.dumps(self._gate(), ensure_ascii=False)
        for secret in ("test-secret", "test-refresh", "client_secret", "refresh_token"):
            self.assertNotIn(secret, report)


@unittest.skipIf(_openssl() is None, "openssl binary is required for Ed25519 consent proofs")
class VaultPathTests(unittest.TestCase):
    def test_default_vault_follows_the_owner_private_vault_contract(self) -> None:
        vault = main.default_private_vault()
        self.assertNotIn("Google Drive", str(vault))
        self.assertNotIn("Dropbox", str(vault))

    def test_environment_override_cannot_point_into_the_repository(self) -> None:
        with self.assertRaises(ValueError):
            main.assert_vault_is_private(ROOT)


if __name__ == "__main__":
    unittest.main()
