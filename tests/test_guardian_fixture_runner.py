"""Synthetic tests for the allowlisted guardian fixture copier."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import test_guardian_fixtures as runner


@unittest.skipUnless(sys.platform.startswith("linux"), "fixture copier requires Linux no-follow reads")
class FixtureCopierTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "source"
        self.root.mkdir()
        (self.root / "nested").mkdir()
        (self.root / "nested/source.py").write_bytes(b"synthetic-source")

    def test_laptop_safety_regressions_are_explicitly_allowlisted(self):
        for path in ("scripts/laptop_bridge_contract_gate.py", "scripts/laptop_wipe_readiness_gate.py",
                     "scripts/laptop_secret_candidates.py", "tests/test_laptop_bridge_contract.py",
                     "tests/test_laptop_wipe_readiness_gate.py", "tests/test_laptop_secret_candidates.py",
                     "config/laptop-owner-approval-bridge-contract.json", "config/laptop-wipe-readiness-contract.json"):
            with self.subTest(path=path):
                self.assertIn(path, runner.SOURCE_FILES)
        for module in ("tests.test_laptop_bridge_contract", "tests.test_laptop_wipe_readiness_gate",
                       "tests.test_laptop_secret_candidates"):
            with self.subTest(module=module):
                self.assertIn(module, runner.TESTS)

    def test_only_explicit_regular_file_is_copied(self):
        self.assertEqual(runner.read_exact(self.root, "nested/source.py"), b"synthetic-source")
        destination = self.base / "fixture"
        destination.mkdir()
        with patch.object(runner, "SOURCE_FILES", ("nested/source.py",)):
            runner.stage_sources(self.root, destination)
        self.assertEqual((destination / "nested/source.py").read_bytes(), b"synthetic-source")
        self.assertTrue((destination / "tests/__init__.py").is_file())
        self.assertTrue((destination / "scripts/__init__.py").is_file())

    def test_leaf_and_parent_symlinks_are_rejected(self):
        target = self.base / "outside"
        target.mkdir()
        outside_file = target / "outside.py"
        outside_file.write_bytes(b"fixture-outside")
        (self.root / "leaf.py").symlink_to(outside_file)
        (self.root / "linked").symlink_to(target, target_is_directory=True)
        for relative in ("leaf.py", "linked/outside.py"):
            with self.subTest(relative=relative), self.assertRaises(OSError):
                runner.read_exact(self.root, relative)
        self.assertEqual(outside_file.read_bytes(), b"fixture-outside")

    def test_root_symlink_is_rejected(self):
        link = self.base / "root-alias"
        link.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            runner.read_exact(link, "nested/source.py")

    def test_hardlinked_and_oversized_sources_are_rejected(self):
        source = self.root / "nested/source.py"
        os.link(source, self.root / "hardlink.py")
        with self.assertRaises(ValueError):
            runner.read_exact(self.root, "nested/source.py")
        large = self.root / "large.py"
        with large.open("wb") as handle:
            handle.truncate(runner.MAX_SOURCE_BYTES + 1)
        with self.assertRaises(ValueError):
            runner.read_exact(self.root, "large.py")

    def test_fifo_is_rejected_without_waiting_for_writer(self):
        fifo = self.root / "pipe.py"
        os.mkfifo(fifo)
        with self.assertRaises(ValueError):
            runner.read_exact(self.root, "pipe.py")

    def test_escape_and_missing_path_fail_closed(self):
        for relative in ("../outside", "/etc/passwd", "nested/../../outside", ""):
            with self.subTest(relative=relative), self.assertRaises(ValueError):
                runner.read_exact(self.root, relative)
        with self.assertRaises(OSError):
            runner.read_exact(self.root, "nested/missing.py")

    def test_changed_source_is_rejected(self):
        original_fstat = os.fstat
        changed = False
        def change_after_first_stat(fd):
            nonlocal changed
            info = original_fstat(fd)
            if not changed and info.st_size == len(b"synthetic-source"):
                changed = True
                with (self.root / "nested/source.py").open("ab") as file:
                    file.write(b"-changed")
            return info
        with patch.object(runner.os, "fstat", side_effect=change_after_first_stat):
            with self.assertRaises(ValueError):
                runner.read_exact(self.root, "nested/source.py")
        self.assertTrue(changed)

    def test_unsupported_features_fail_before_opening(self):
        with patch.object(runner.sys, "platform", "win32"), \
             patch.object(runner.os, "open") as opened:
            with self.assertRaises(ValueError):
                runner.read_exact(self.root, "nested/source.py")
            opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
