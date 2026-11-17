"""Fail-closed unit tests for the isolated synthetic Disaster-Recovery drill."""
from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts import disaster_recovery_drill as drill

ROOT = Path(__file__).resolve().parents[1]


class DisasterRecoveryDrillTests(unittest.TestCase):
    def test_plan_validation_and_synthetic_drill_pass_without_reading_excluded_files(self):
        with tempfile.TemporaryDirectory(prefix="dr-plan-only-") as tmp:
            root = Path(tmp)
            target = root / "config/disaster-recovery-plan.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / "config/disaster-recovery-plan.json").read_bytes())
            # Excluded backup receipt is intentionally absent in this isolated root.
            receipt, failures = drill.run_synthetic_drill(root)
        self.assertEqual(failures, [])
        self.assertTrue(receipt["ok"])
        self.assertEqual(receipt["state"], "SYNTHETIC_DRILL_PASS_OWNER_GATED")
        self.assertEqual(receipt["steps_verified"], 10)
        self.assertIs(receipt["synthetic_drill_only"], True)
        self.assertIs(receipt["protected_source_read"], False)
        self.assertIs(receipt["live_restore_performed"], False)
        self.assertIs(receipt["full_disaster_recovery_proven"], False)
        self.assertEqual(receipt["drill_result"]["restored_file_count"], len(drill.SYNTHETIC_FILES))
        self.assertIs(receipt["drill_result"]["executed_extracted_code"], False)

    def test_plan_overclaim_and_step_drift_fail_closed(self):
        plan = json.loads((ROOT / "config/disaster-recovery-plan.json").read_text(encoding="utf-8"))
        bad_boundary = copy.deepcopy(plan)
        bad_boundary["boundaries"]["protected_folder_read_authorized_now"] = True
        self.assertIn("recovery plan boundary overclaim drift", drill.validate_plan(bad_boundary))

        bad_steps = copy.deepcopy(plan)
        bad_steps["rehearsal_steps"][0]["automatic"] = True
        self.assertIn("isolated recovery step order or owner gate drift", drill.validate_plan(bad_steps))

    def test_tampered_archive_sha256_and_count_mismatch_fail_closed(self):
        archive_bytes, manifest = drill.build_synthetic_bundle()
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "restore"
            bad_manifest = copy.deepcopy(manifest)
            bad_manifest["archive_sha256"] = "0" * 64
            with self.assertRaisesRegex(drill.DrillError, "archive SHA-256 mismatch"):
                drill.execute_isolated_restore(archive_bytes, bad_manifest, dest)
            self.assertFalse(dest.exists())

            bad_count = copy.deepcopy(manifest)
            bad_count["tracked_file_count"] = 999
            with self.assertRaisesRegex(drill.DrillError, "manifest file count"):
                drill.execute_isolated_restore(archive_bytes, bad_count, dest)
            self.assertFalse(dest.exists())

    def test_zip_slip_and_symlink_entries_are_blocked_before_extraction(self):
        # Zip-slip traversal
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../escape.txt", b"bad")
        slip_bytes = buf.getvalue()
        slip_manifest = {
            "archive_sha256": drill._sha256_bytes(slip_bytes),
            "tracked_file_count": 1,
            "files": {"../escape.txt": drill._sha256_bytes(b"bad")},
        }
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "restore"
            with self.assertRaisesRegex(drill.DrillError, "unsafe path"):
                drill.execute_isolated_restore(slip_bytes, slip_manifest, dest)
            self.assertFalse(dest.exists())

        # Symlink member
        buf2 = io.BytesIO()
        with zipfile.ZipFile(buf2, "w") as zf:
            info = zipfile.ZipInfo("link.txt")
            info.external_attr = (0o120777) << 16
            zf.writestr(info, b"/etc/passwd")
        link_bytes = buf2.getvalue()
        link_manifest = {
            "archive_sha256": drill._sha256_bytes(link_bytes),
            "tracked_file_count": 1,
            "files": {"link.txt": drill._sha256_bytes(b"/etc/passwd")},
        }
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "restore"
            with self.assertRaisesRegex(drill.DrillError, "symlink entry blocked"):
                drill.execute_isolated_restore(link_bytes, link_manifest, dest)
            self.assertFalse(dest.exists())

    def test_existing_destination_is_never_overwritten_or_merged(self):
        archive_bytes, manifest = drill.build_synthetic_bundle()
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "existing"
            dest.mkdir()
            marker = dest / "keep.txt"
            marker.write_text("original", encoding="utf-8")
            with self.assertRaisesRegex(drill.DrillError, "destination already exists"):
                drill.execute_isolated_restore(archive_bytes, manifest, dest)
            self.assertEqual(marker.read_text(encoding="utf-8"), "original")

    def test_summary_only_output_is_scanner_safe_without_long_hex_digests(self):
        receipt, failures = drill.run_synthetic_drill(ROOT)
        self.assertEqual(failures, [])
        line = drill.format_summary_line(receipt)
        self.assertIn("DR_SYNTHETIC_DRILL_OK", line)
        self.assertIn("protected_source_read=false", line)
        self.assertIn("live_restore_performed=false", line)
        self.assertNotRegex(line, r"[0-9a-fA-F]{16,}")


if __name__ == "__main__":
    unittest.main()
