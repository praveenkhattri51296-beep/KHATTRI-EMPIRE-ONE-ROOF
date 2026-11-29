"""Fail-closed unit tests for the isolated synthetic Disaster-Recovery drill."""
from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from scripts import disaster_recovery_drill as drill

ROOT = Path(__file__).resolve().parents[1]


class DisasterRecoveryDrillTests(unittest.TestCase):
    def test_recovery_head_probe_is_bounded_noninteractive_and_filtered(self):
        from scripts import disaster_recovery_gate as gate
        import subprocess
        from types import SimpleNamespace
        with patch.dict('os.environ', {'RECOVERY_PROBE_SECRET_FIXTURE': 'do-not-inherit'}), \
                patch.object(gate.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='a' * 40 + '\n')) as run:
            self.assertEqual(gate.head_sha(Path('synthetic-root')), 'a' * 40)
        options = run.call_args.kwargs
        self.assertEqual(options.get('stdin'), subprocess.DEVNULL)
        self.assertGreater(options.get('timeout', 0), 0)
        self.assertLessEqual(options['timeout'], 2)
        self.assertNotIn('RECOVERY_PROBE_SECRET_FIXTURE', options.get('env', {'RECOVERY_PROBE_SECRET_FIXTURE': ''}))
        self.assertEqual(options['env']['GIT_NO_LAZY_FETCH'], '1')
        self.assertEqual(options['env']['GIT_ALLOW_PROTOCOL'], '')

    def test_recovery_head_probe_failure_is_unconfirmed_without_traceback(self):
        from scripts import disaster_recovery_gate as gate
        import subprocess
        for error in (OSError('private-fixture'), subprocess.TimeoutExpired('git', 2)):
            with self.subTest(kind=type(error).__name__), patch.object(gate.subprocess, 'run', side_effect=error):
                self.assertIsNone(gate.head_sha(Path('synthetic-root')))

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

    def test_unsafe_or_ambiguous_plan_blocks_before_bundle_creation(self):
        original = (ROOT / 'config/disaster-recovery-plan.json').read_bytes()
        for mode in ('duplicate', 'symlink', 'hardlink', 'deep', 'oversized'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                path = root / drill.PLAN_REL
                path.parent.mkdir()
                source = root / 'synthetic-plan.json'
                source.write_bytes(original)
                if mode == 'duplicate':
                    path.write_bytes(original.rstrip()[:-1] + b',"mode":"PLAN_ONLY_OWNER_GATED"}')
                elif mode == 'symlink':
                    path.symlink_to(source)
                elif mode == 'hardlink':
                    drill.os.link(source, path)
                elif mode == 'deep':
                    path.write_bytes(b'{"x":' + b'[' * 5000 + b'0' + b']' * 5000 + b'}')
                else:
                    path.write_bytes(original + b' ' * 200000)
                before = path.read_bytes()
                with patch.object(drill, 'build_synthetic_bundle', side_effect=AssertionError('invalid input reached bundle creation')) as build:
                    receipt, failures = drill.run_synthetic_drill(root)
                self.assertTrue(failures)
                self.assertFalse(receipt['ok'])
                self.assertIsNone(receipt['drill_result'])
                build.assert_not_called()
                self.assertEqual(path.read_bytes(), before)

    def test_malformed_steps_produce_blocked_receipt_without_traceback(self):
        plan = json.loads((ROOT / 'config/disaster-recovery-plan.json').read_bytes())
        plan['rehearsal_steps'] = None
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); path = root / drill.PLAN_REL
            path.parent.mkdir(); path.write_text(json.dumps(plan))
            receipt, failures = drill.run_synthetic_drill(root)
        self.assertTrue(failures)
        self.assertFalse(receipt['ok'])
        self.assertEqual(receipt['steps_verified'], 0)

    def test_plan_hash_pins_and_requirement_rows_are_typed_not_coerced(self):
        original = json.loads((ROOT / 'config/disaster-recovery-plan.json').read_bytes())
        for field, value in (('source_commit', int('1' * 40)), ('package_sha256', int('1' * 64))):
            plan = copy.deepcopy(original); plan['source'][field] = value
            with self.subTest(field=field):
                self.assertTrue(drill.validate_plan(plan))
        plan = copy.deepcopy(original)
        plan['required_before_execution'] = [{'text': row} for row in plan['required_before_execution']]
        self.assertTrue(drill.validate_plan(plan))

    def test_plan_overclaim_and_step_drift_fail_closed(self):
        plan = json.loads((ROOT / "config/disaster-recovery-plan.json").read_text(encoding="utf-8"))
        bad_boundary = copy.deepcopy(plan)
        bad_boundary["boundaries"]["protected_folder_read_authorized_now"] = True
        self.assertIn("recovery plan boundary overclaim drift", drill.validate_plan(bad_boundary))

        bad_steps = copy.deepcopy(plan)
        bad_steps["rehearsal_steps"][0]["automatic"] = True
        self.assertIn("isolated recovery step order or owner gate drift", drill.validate_plan(bad_steps))

    def test_plan_integer_fields_do_not_accept_boolean_or_float_aliases(self):
        plan = json.loads((ROOT / 'config/disaster-recovery-plan.json').read_text())
        for value in (True, 1.0):
            for field in ('count', 'order'):
                bad = copy.deepcopy(plan)
                if field == 'count':
                    bad['source']['tracked_file_count'] = value
                else:
                    bad['rehearsal_steps'][0]['order'] = value
                with self.subTest(field=field, value=value):
                    self.assertTrue(drill.validate_plan(bad))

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

    def test_bad_member_digest_is_rejected_before_destination_creation(self):
        archive, manifest = drill.build_synthetic_bundle()
        manifest['files'][next(iter(manifest['files']))] = '0' * 64
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / 'restore'
            with self.assertRaises(drill.DrillError):
                drill.execute_isolated_restore(archive, manifest, dest)
            self.assertFalse(dest.exists())

    def test_short_writes_are_completed_without_losing_bytes(self):
        archive, manifest = drill.build_synthetic_bundle()
        real_write = drill.os.write
        def short_write(fd, data):
            return real_write(fd, data[:3])
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / 'restore'
            with patch.object(drill.os, 'write', side_effect=short_write):
                result = drill.execute_isolated_restore(archive, manifest, dest)
            self.assertEqual(result['restored_file_count'], len(drill.SYNTHETIC_FILES))
            for rel, expected in drill.SYNTHETIC_FILES.items():
                self.assertEqual((dest / rel).read_bytes(), expected)

    def test_zero_progress_write_fails_instead_of_looping(self):
        archive, manifest = drill.build_synthetic_bundle()
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(drill.os, 'write', return_value=0):
                with self.assertRaisesRegex(drill.DrillError, 'write'):
                    drill.execute_isolated_restore(archive, manifest, Path(tmp) / 'restore')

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

    def test_special_archive_types_are_rejected_before_decompression(self):
        import stat
        for mode in (stat.S_IFIFO, stat.S_IFCHR, stat.S_IFBLK, stat.S_IFSOCK, stat.S_IFDIR):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, 'w') as archive:
                    info = zipfile.ZipInfo('fixture.txt')
                    info.create_system = 3
                    info.external_attr = (mode | 0o600) << 16
                    archive.writestr(info, b'fixture')
                raw = buffer.getvalue()
                manifest = {'archive_sha256': drill._sha256_bytes(raw), 'tracked_file_count': 1,
                            'files': {'fixture.txt': drill._sha256_bytes(b'fixture')}}
                destination = Path(tmp) / 'restore'
                with patch.object(zipfile.ZipFile, 'open', side_effect=AssertionError('special entry reached decompression')):
                    with self.assertRaises(drill.DrillError):
                        drill.execute_isolated_restore(raw, manifest, destination)
                self.assertFalse(destination.exists())

    def test_archive_limits_are_checked_before_any_member_decompression(self):
        payloads = ({'large.txt': b'x' * (drill.MAX_SYNTHETIC_BYTES + 1)},
                    {f'item-{i}.txt': b'x' for i in range(drill.MAX_SYNTHETIC_ENTRIES + 1)},
                    {'one.txt': b'a' * 600000, 'two.txt': b'b' * 600000})
        for files in payloads:
            archive, manifest = drill.build_synthetic_bundle(files)
            with self.subTest(files=len(files)), tempfile.TemporaryDirectory() as td:
                dest = Path(td) / 'restore'
                with patch.object(zipfile.ZipFile, 'open', side_effect=AssertionError('no decompression before bounds')):
                    with self.assertRaisesRegex(drill.DrillError, 'synthetic drill bound'):
                        drill.execute_isolated_restore(archive, manifest, dest)
                self.assertFalse(dest.exists())

    def test_windows_unsafe_paths_and_case_aliases_refused_before_extraction(self):
        for name in ('folder/data:stream', 'CON.txt', 'dir/NUL', 'dir/LPT1.log',
                     'dir/name.', 'dir/name ', 'dir/bad?.txt', 'dir/line\\n.txt'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as td:
                archive, manifest = drill.build_synthetic_bundle({name: b'fixture'})
                dest = Path(td) / 'restore'
                with self.assertRaisesRegex(drill.DrillError, 'unsafe path'):
                    drill.execute_isolated_restore(archive, manifest, dest)
                self.assertFalse(dest.exists())
        archive, manifest = drill.build_synthetic_bundle({'Folder/a.txt': b'a', 'folder/A.txt': b'b'})
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'restore'
            with self.assertRaisesRegex(drill.DrillError, 'duplicate archive entry'):
                drill.execute_isolated_restore(archive, manifest, dest)
            self.assertFalse(dest.exists())

    def test_file_directory_conflicts_and_corrupt_crc_leave_destination_absent(self):
        archive, manifest = drill.build_synthetic_bundle({'folder': b'a', 'folder/a.txt': b'b'})
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'restore'
            with self.assertRaisesRegex(drill.DrillError, 'file-directory path conflict'):
                drill.execute_isolated_restore(archive, manifest, dest)
            self.assertFalse(dest.exists())
        marker = b'UNIQUE-SYNTHETIC-CRC-FIXTURE'
        archive, manifest = drill.build_synthetic_bundle({'fixture.txt': marker})
        self.assertEqual(archive.count(marker), 1)
        corrupt = archive.replace(marker, b'X' + marker[1:])
        manifest['archive_sha256'] = drill._sha256_bytes(corrupt)
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / 'restore'
            with self.assertRaisesRegex(drill.DrillError, 'corrupt archive entry'):
                drill.execute_isolated_restore(corrupt, manifest, dest)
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
