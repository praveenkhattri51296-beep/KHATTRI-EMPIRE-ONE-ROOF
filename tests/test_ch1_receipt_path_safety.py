"""Regression tests for CH1 Line 1's private, local evidence boundary.

All evidence in these tests is synthetic and confined to a temporary directory.
"""
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from scripts import ch1_owner_receipt_gate as gate
from scripts.ch1_owner_receipt_gate import REQUIRED_SCOPE, evaluate


ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 11, 13, 12, tzinfo=timezone.utc)


class Ch1ReceiptPathSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ch1-path-test-")
        self.addCleanup(self.temp.cleanup)
        self.parent = Path(self.temp.name)
        self.root = self.parent / "repository"
        (self.root / "config").mkdir(parents=True)
        (self.root / "state").mkdir()
        self.contract_path = self.root / "config/ch1-control-contract.json"
        self.contract = json.loads((ROOT / "config/ch1-control-contract.json").read_text())
        self.contract_path.write_text(json.dumps(self.contract))
        self.receipt_path = self.root / "state/ch1-owner-control-receipt.json"
        self.pin_path = self.root / "state/ch1-independent-channel-pin.json"
        channel_id = "UC" + "x" * 22  # Fictional, never a real channel ID.
        self.receipt = {
            "schema": 2,
            "observed_at": "2026-11-13T00:00:00Z",
            "handle": self.contract["expected_handle"],
            "channel_id": channel_id,
            "verified_scopes": [REQUIRED_SCOPE],
            **{field: True for field in self.contract["receipt_required_true"]},
            "verifier_build_id": self.contract["verifier_build_id"],
            "channel_identity_evidence_reference": "synthetic-identity-only",
            "execution_evidence_reference": "synthetic-execution-only",
        }
        self.pin = {
            "schema": 1,
            "handle": self.contract["expected_handle"],
            "channel_id": channel_id,
            "source": "owner-confirmed-youtube-studio-advanced-settings",
        }
        self.receipt_path.write_text(json.dumps(self.receipt))
        self.pin_path.write_text(json.dumps(self.pin))

    def assert_blocked(self):
        report, failures = evaluate(self.root, NOW)
        self.assertEqual(report["state"], "BLOCKED")
        self.assertFalse(report["ok"])
        self.assertTrue(failures)
        self.assertFalse(report["authorizes_publish"])
        self.assertFalse(report["authorizes_branding_change"])

    def symlink(self, link, target, *, directory=False):
        try:
            link.symlink_to(target, target_is_directory=directory)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")

    def test_correct_local_evidence_still_verifies_read_only(self):
        report, failures = evaluate(self.root, NOW)
        self.assertFalse(failures)
        self.assertEqual(report["state"], "VERIFIED_READ_ONLY_OWNER_CONTROL")
        self.assertFalse(report["authorizes_publish"])
        self.assertFalse(report["authorizes_branding_change"])

    def test_alternative_contract_paths_block_without_touching_evidence(self):
        outside = self.parent / "outside.json"
        outside.write_text(json.dumps(self.receipt))
        before = outside.read_bytes()
        for value in (
            str(outside),
            "../outside.json",
            "state/../state/ch1-owner-control-receipt.json",
            "state/another-receipt.json",
            "state\\ch1-owner-control-receipt.json",
        ):
            with self.subTest(value=value):
                self.contract["optional_owner_receipt"] = value
                self.contract_path.write_text(json.dumps(self.contract))
                self.assert_blocked()
                self.assertEqual(outside.read_bytes(), before)
                self.assertEqual(json.loads(self.receipt_path.read_text()), self.receipt)

    def test_owner_selected_channel_and_verifier_identity_cannot_drift(self):
        variants = (
            ("channel", "Different Channel"),
            ("expected_handle", "@different_channel"),
            ("verifier_build_id", "different-verifier"),
        )
        for key, value in variants:
            with self.subTest(field=key):
                contract = {**self.contract, key: value}
                receipt = dict(self.receipt)
                pin = dict(self.pin)
                if key == "expected_handle":
                    receipt["handle"] = value
                    pin["handle"] = value
                if key == "verifier_build_id":
                    receipt["verifier_build_id"] = value
                self.contract_path.write_text(json.dumps(contract))
                self.receipt_path.write_text(json.dumps(receipt))
                self.pin_path.write_text(json.dumps(pin))
                self.assert_blocked()

    def test_existing_or_dangling_receipt_symlink_blocks(self):
        outside = self.parent / "outside.json"
        outside.write_text(json.dumps(self.receipt))
        before = outside.read_bytes()
        self.receipt_path.unlink()
        for target in (outside, self.parent / "does-not-exist.json"):
            with self.subTest(target=target.name):
                self.symlink(self.receipt_path, target)
                try:
                    self.assert_blocked()
                    self.assertTrue(self.receipt_path.is_symlink())
                    self.assertEqual(outside.read_bytes(), before)
                finally:
                    self.receipt_path.unlink()

    def test_symlinked_state_directory_blocks_both_private_inputs(self):
        outside_state = self.parent / "outside-state"
        shutil.move(str(self.root / "state"), str(outside_state))
        self.symlink(self.root / "state", outside_state, directory=True)
        before = (outside_state / self.receipt_path.name).read_bytes()
        self.assert_blocked()
        self.assertEqual((outside_state / self.receipt_path.name).read_bytes(), before)

    def test_non_regular_receipt_is_blocked_not_treated_as_missing(self):
        self.receipt_path.unlink()
        self.receipt_path.mkdir()
        self.assert_blocked()
        self.receipt_path.rmdir()
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.receipt_path)
            self.assert_blocked()  # Must never wait for a FIFO writer.

    def test_oversized_private_json_is_blocked(self):
        for path, value in ((self.receipt_path, self.receipt), (self.pin_path, self.pin)):
            with self.subTest(name=path.name):
                original = path.read_bytes()
                path.write_text(" " * 25_000 + json.dumps(value))
                self.assert_blocked()
                path.write_bytes(original)

    def test_private_evidence_with_other_hard_links_blocks(self):
        for path in (self.receipt_path, self.pin_path):
            with self.subTest(name=path.name):
                outside = self.parent / ("hardlinked-" + path.name)
                try:
                    os.link(path, outside)
                except (OSError, NotImplementedError) as exc:
                    self.skipTest(f"hard links unavailable: {exc}")
                try:
                    before = outside.read_bytes()
                    self.assert_blocked()
                    self.assertEqual(outside.read_bytes(), before)
                finally:
                    outside.unlink()

    def test_symlinked_contract_is_blocked(self):
        outside = self.parent / "outside-contract.json"
        outside.write_bytes(self.contract_path.read_bytes())
        self.contract_path.unlink()
        self.symlink(self.contract_path, outside)
        self.assert_blocked()

    def test_invalid_or_excessively_nested_json_blocks_without_crashing(self):
        for raw in (b"\xff", b"[" * 1100 + b"]" * 1100):
            with self.subTest(kind="utf8" if raw == b"\xff" else "nesting"):
                self.receipt_path.write_bytes(raw)
                self.assert_blocked()

    def test_portable_path_checks_preserve_pending_and_reject_a_symlink(self):
        with mock.patch.object(gate, "HAS_SAFE_DIR_FD", False):
            report, failures = evaluate(self.root, NOW)
            self.assertFalse(failures)
            self.assertEqual(report["state"], "VERIFIED_READ_ONLY_OWNER_CONTROL")
            self.receipt_path.unlink()
            report, failures = evaluate(self.root, NOW)
            self.assertFalse(failures)
            self.assertEqual(report["state"], "PENDING_OWNER_RECEIPT")
            outside = self.parent / "outside.json"
            outside.write_text(json.dumps(self.receipt))
            self.symlink(self.receipt_path, outside)
            self.assert_blocked()

    @unittest.skipUnless(gate.HAS_SAFE_DIR_FD, "descriptor-relative no-follow unavailable")
    def test_state_directory_replaced_by_symlink_at_open_never_reads_target(self):
        outside_state = self.parent / "other-state"
        shutil.copytree(self.root / "state", outside_state)
        protected = {((outside_state / path.name).stat().st_dev, (outside_state / path.name).stat().st_ino)
                     for path in (self.pin_path, self.receipt_path)}
        real_open, real_read = os.open, os.read
        swapped = False

        def racing_open(name, flags, *args, **kwargs):
            nonlocal swapped
            if not swapped and name == "state" and "dir_fd" in kwargs:
                (self.root / "state").rename(self.parent / "original-state")
                self.symlink(self.root / "state", outside_state, directory=True)
                swapped = True
            return real_open(name, flags, *args, **kwargs)

        def guarded_read(fd, count):
            info = os.fstat(fd)
            self.assertNotIn((info.st_dev, info.st_ino), protected)
            return real_read(fd, count)

        with mock.patch.object(gate.os, "open", side_effect=racing_open), \
             mock.patch.object(gate.os, "read", side_effect=guarded_read):
            self.assert_blocked()
        self.assertTrue(swapped)

    def test_file_replaced_by_symlink_at_open_never_reads_target(self):
        outside = self.parent / "outside.json"
        outside.write_text(json.dumps(self.receipt))
        outside_info = outside.stat()
        real_open, real_read = os.open, os.read
        swapped = False

        def racing_open(name, flags, *args, **kwargs):
            nonlocal swapped
            if not swapped and (name == self.receipt_path.name or name == self.receipt_path):
                self.receipt_path.unlink()
                self.symlink(self.receipt_path, outside)
                swapped = True
            return real_open(name, flags, *args, **kwargs)

        def guarded_read(fd, count):
            info = os.fstat(fd)
            self.assertNotEqual((info.st_dev, info.st_ino), (outside_info.st_dev, outside_info.st_ino))
            return real_read(fd, count)

        # Exercise both Linux descriptor-relative opening and the portable fallback.
        for use_fd in (True, False):
            if use_fd and not gate.HAS_SAFE_DIR_FD:
                continue
            with self.subTest(directory_fd=use_fd):
                if self.receipt_path.is_symlink():
                    self.receipt_path.unlink()
                    self.receipt_path.write_text(json.dumps(self.receipt))
                swapped = False
                nofollow = getattr(os, "O_NOFOLLOW", 0) if use_fd else 0
                with mock.patch.object(gate, "HAS_SAFE_DIR_FD", use_fd), \
                     mock.patch.object(gate.os, "O_NOFOLLOW", nofollow, create=True), \
                     mock.patch.object(gate.os, "open", side_effect=racing_open), \
                     mock.patch.object(gate.os, "read", side_effect=guarded_read):
                    self.assert_blocked()
                self.assertTrue(swapped)
                self.assertTrue(self.receipt_path.is_symlink())


if __name__ == "__main__":
    unittest.main()
