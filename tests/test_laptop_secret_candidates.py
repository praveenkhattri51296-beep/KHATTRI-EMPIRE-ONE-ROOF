"""Only fabricated filesystem fixtures; no laptop, cloud, secrets or archives."""
from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts import laptop_secret_candidates as inventory


class CandidateNameTests(unittest.TestCase):
    def test_expected_name_shapes_are_only_candidates(self):
        for name in ("token.json", "refresh_token.json", "credentials.json", "client_secret_1.json",
                     "service-account.json", "api_key.txt", ".env", ".env.local"):
            with self.subTest(name=name):
                self.assertTrue(inventory.candidate_filename(name))
        for name in ("story.txt", "token-backup.zip", "credentials.7z", "passwords.json",
                     "token-vault.json", "owner-safe-archive-token.json", "private.pem",
                     "token.key", "secret.p12", "token.pfx", "id_rsa", "id_ed25519",
                     "secret.kdbx", "token.kwallet", "id_ecdsa", "id_dsa"):
            with self.subTest(name=name):
                self.assertFalse(inventory.candidate_filename(name))

    def test_owner_reported_drives_are_the_only_cli_candidates(self):
        self.assertEqual(inventory.DRIVES, ("C", "D", "E", "F", "G"))

    def test_reparse_attributes_are_not_followed(self):
        ordinary = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0)
        junction = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=inventory.REPARSE_POINT)
        symlink = SimpleNamespace(st_mode=stat.S_IFLNK, st_file_attributes=0)
        self.assertFalse(inventory.unsafe_link(ordinary))
        self.assertTrue(inventory.unsafe_link(junction))
        self.assertTrue(inventory.unsafe_link(symlink))


class MetadataInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="synthetic-laptop-inventory-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "fake-drive"
        self.root.mkdir()

    def test_metadata_only_never_opens_or_mutates_candidate_files(self):
        folder = self.root / "project"
        folder.mkdir()
        candidate = folder / "credentials.json"
        candidate.write_text("synthetic private bytes; never read by scanner", encoding="utf-8")
        (folder / "normal.txt").write_text("fixture", encoding="utf-8")
        found = []
        with patch("builtins.open", side_effect=AssertionError("file contents opened")), \
             patch("io.open", side_effect=AssertionError("file contents opened")), \
             patch.object(os, "open", side_effect=AssertionError("raw file opened")), \
             patch.object(os, "remove", side_effect=AssertionError("file removed")), \
             patch.object(os, "unlink", side_effect=AssertionError("file unlinked")), \
             patch.object(os, "rename", side_effect=AssertionError("file renamed")), \
             patch.object(os, "replace", side_effect=AssertionError("file replaced")), \
             patch.object(os, "chmod", side_effect=AssertionError("permissions changed")):
            report = inventory.scan_root(self.root, found.append)
        self.assertEqual(report["state"], "SCOPED_METADATA_SCAN")
        self.assertEqual(report["candidate_names"], 1)
        self.assertEqual([row["path"] for row in found], [str(candidate)])
        self.assertEqual(candidate.read_text(encoding="utf-8"), "synthetic private bytes; never read by scanner")
        self.assertNotIn(str(candidate), json.dumps(report))
        self.assertNotIn("synthetic private bytes", json.dumps(report))

    def test_candidate_rows_carry_path_and_modified_time_without_content(self):
        """The Owner asked to see where a file is and when it changed -- not what is in it."""
        folder = self.root / "downloads"
        folder.mkdir()
        candidate = folder / "client_secret_123.json"
        candidate.write_text("synthetic private bytes; never read by scanner", encoding="utf-8")
        found = []
        with patch("builtins.open", side_effect=AssertionError("file contents opened")), \
             patch.object(os, "open", side_effect=AssertionError("raw file opened")):
            report = inventory.scan_root(self.root, found.append)
        self.assertEqual(report["candidate_names"], 1)
        self.assertEqual(len(found), 1)
        row = found[0]
        # Three fields, and nothing else: the name, where it lives, when it changed.
        self.assertEqual(set(row), {"path", "modified_utc", "size_bytes"})
        self.assertEqual(row["path"], str(candidate))
        self.assertGreater(row["size_bytes"], 0)
        self.assertRegex(row["modified_utc"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        # A row is metadata, so it can never leak file content.
        self.assertNotIn("synthetic private bytes", json.dumps(row))

    def test_a_candidate_that_vanishes_between_stat_and_report_is_skipped(self):
        """A racing path change must not raise, and must not invent a modified time."""
        folder = self.root / "racing"
        folder.mkdir()
        (folder / "token.json").write_text("synthetic", encoding="utf-8")
        original = inventory._candidate_row

        def explode(_entry):
            raise OSError("vanished")

        found = []
        with patch.object(inventory, "_candidate_row", side_effect=explode):
            report = inventory.scan_root(self.root, found.append)
        self.assertEqual(report["candidate_names"], 1)
        self.assertEqual(found, [])
        self.assertIs(original, inventory._candidate_row)

    def test_the_owner_requested_name_shapes_are_all_matched(self):
        """Exactly the two globs the Owner named: client_secret*.json and token*.json."""
        for name in ("client_secret.json", "client_secret_123.json", "token.json",
                     "tokens.json", "token_youtube.json", "my_token.json"):
            with self.subTest(name=name):
                self.assertTrue(inventory.candidate_filename(name))

    def test_protected_directories_and_archives_are_not_entered_or_read(self):
        for name in ("owner-control-center", "Owner Secure Control Center", "Owner Safe Archive",
                     "PERSONAL_ENCRYPTED_VAULT", "DO NOT TOUCH — KHATTRI HERE", "Trading", "AppData", ".git"):
            directory = self.root / name
            directory.mkdir()
            (directory / "token.json").write_text("synthetic", encoding="utf-8")
        (self.root / "credentials.zip").write_text("not opened", encoding="utf-8")
        (self.root / "token.txt").write_text("not opened", encoding="utf-8")
        visited = []
        actual_scandir = os.scandir
        def track(path):
            visited.append(str(path))
            return actual_scandir(path)
        with patch.object(inventory.os, "scandir", side_effect=track):
            report = inventory.scan_root(self.root)
        self.assertEqual(report["candidate_names"], 1)
        self.assertEqual(report["excluded_names"], 9)
        self.assertEqual(visited, [str(self.root)])
        self.assertTrue((self.root / "credentials.zip").exists())

    def test_excluded_names_are_skipped_before_requesting_entry_metadata(self):
        class PoisonEntry:
            def __init__(self, name):
                self.name = name
            @property
            def path(self):
                raise AssertionError("excluded path inspected")
            def stat(self, **kwargs):
                raise AssertionError("excluded entry statted")
        class Entries:
            def __enter__(self):
                return iter([PoisonEntry("Owner Safe Archive"), PoisonEntry("token.zip"),
                             PoisonEntry("secret.pem"), PoisonEntry("id_ed25519")])
            def __exit__(self, *args):
                return False
        with patch.object(inventory.os, "scandir", return_value=Entries()):
            report = inventory.scan_root(self.root)
        self.assertEqual(report["excluded_names"], 4)
        self.assertEqual(report["candidate_names"], 0)

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks unavailable")
    def test_symlinks_and_symlink_root_are_not_traversed(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "token.json").write_text("synthetic", encoding="utf-8")
        (self.root / "alias").symlink_to(outside, target_is_directory=True)
        report = inventory.scan_root(self.root)
        self.assertEqual(report["links_or_reparse_points"], 1)
        self.assertEqual(report["candidate_names"], 0)
        root_alias = self.base / "root-alias"
        root_alias.symlink_to(self.root, target_is_directory=True)
        with patch.object(inventory.os, "scandir", side_effect=AssertionError("unsafe root scanned")):
            self.assertEqual(inventory.scan_root(root_alias)["state"], "UNSAFE_ROOT")

    def test_entry_and_depth_limits_report_incomplete_scope(self):
        (self.root / "first.txt").write_text("a", encoding="utf-8")
        (self.root / "second.txt").write_text("b", encoding="utf-8")
        self.assertTrue(inventory.scan_root(self.root, max_entries=1)["entry_limit_reached"])
        nested = self.root / "nested"
        nested.mkdir()
        (nested / "token.json").write_text("synthetic", encoding="utf-8")
        limited = inventory.scan_root(self.root, max_depth=0)
        self.assertEqual(limited["candidate_names"], 0)
        self.assertEqual(limited["depth_limited_directories"], 1)

    def test_missing_root_and_unreadable_directory_do_not_claim_absence(self):
        self.assertEqual(inventory.scan_root(self.root / "missing")["state"], "NOT_OBSERVED")
        with patch.object(inventory.os, "scandir", side_effect=PermissionError("private details")):
            report = inventory.scan_root(self.root)
        self.assertEqual(report["unreadable_entries"], 1)
        self.assertNotIn("private details", json.dumps(report))

    def test_invalid_limits_fail_before_any_filesystem_read(self):
        with patch.object(inventory.os, "stat", side_effect=AssertionError("unexpected stat")):
            for kwargs in ({"max_entries": 0}, {"max_entries": True}, {"max_depth": -1},
                           {"max_depth": inventory.MAX_DEPTH + 1}):
                with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                    inventory.scan_root(self.root, **kwargs)


class CommandTests(unittest.TestCase):
    def test_non_windows_blocks_before_probing_drives(self):
        errors = io.StringIO()
        with patch.object(inventory.sys, "platform", "linux"), \
             patch.object(inventory.os, "stat", side_effect=AssertionError("unexpected stat")), \
             patch.object(inventory.os, "scandir", side_effect=AssertionError("unexpected scan")), \
             contextlib.redirect_stderr(errors):
            self.assertEqual(inventory.main([]), 2)
        self.assertIn("no drives were scanned", errors.getvalue())

    def test_windows_cli_and_all_flags_are_on_hold_before_any_drive_access(self):
        self.assertIs(inventory.REAL_LAPTOP_SCAN_HELD, True)
        for args in ([], ["--show-paths"]):
            errors = io.StringIO()
            with self.subTest(args=args), patch.object(inventory.sys, "platform", "win32"), \
                 patch.object(inventory.os, "stat", side_effect=AssertionError("unexpected stat")), \
                 patch.object(inventory.os, "scandir", side_effect=AssertionError("unexpected scan")), \
                 contextlib.redirect_stderr(errors):
                self.assertEqual(inventory.main(args), 2)
            self.assertIn("on safety hold", errors.getvalue())
            self.assertIn("no drives were scanned", errors.getvalue())

    def test_noninteractive_path_output_is_blocked_before_scan(self):
        errors = io.StringIO()
        output = io.StringIO()  # isatty() is False
        # Exercise prospective behavior only; the real CLI remains held.
        with patch.object(inventory.sys, "platform", "win32"), \
             patch.object(inventory, "REAL_LAPTOP_SCAN_HELD", False), \
             patch.object(inventory, "scan_root", side_effect=AssertionError("unexpected scan")), \
             contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            self.assertEqual(inventory.main(["--show-paths"]), 2)
        self.assertEqual(output.getvalue(), "")
        self.assertIn("interactive terminal", errors.getvalue())

    def test_default_cli_uses_only_fixed_drive_roots_and_no_path_callback(self):
        roots = []
        row = {"state": "SCOPED_METADATA_SCAN", "entries_examined": 1, "candidate_names": 1,
               "excluded_names": 0, "links_or_reparse_points": 0, "other_device_entries": 0,
               "unreadable_entries": 0, "depth_limited_directories": 0, "entry_limit_reached": False}
        def fake_scan(root, callback):
            roots.append(str(root))
            self.assertIsNone(callback)
            return dict(row)
        output = io.StringIO()
        with patch.object(inventory.sys, "platform", "win32"), \
             patch.object(inventory, "REAL_LAPTOP_SCAN_HELD", False), \
             patch.object(inventory, "scan_root", side_effect=fake_scan), contextlib.redirect_stdout(output):
            self.assertEqual(inventory.main([]), 0)
        self.assertEqual(roots, [letter + ":\\" for letter in inventory.DRIVES])
        report = json.loads(output.getvalue())
        self.assertEqual([r["drive"] for r in report["drives"]], list(inventory.DRIVES))
        self.assertFalse(report["file_contents_read"])
        self.assertFalse(report["vault_unlocked_by_tool"])
        self.assertFalse(report["file_writes_attempted"])
        self.assertFalse(report["all_files_searched"])
        self.assertFalse(report["candidate_names_confirm_credentials"])
        self.assertFalse(report["windows_runtime_verified"])

    def test_incomplete_drive_or_skipped_reparse_returns_attention(self):
        row = {"state": "SCOPED_METADATA_SCAN", "entries_examined": 0, "candidate_names": 0,
               "excluded_names": 0, "links_or_reparse_points": 1, "other_device_entries": 0,
               "unreadable_entries": 0, "depth_limited_directories": 0, "entry_limit_reached": False}
        for changed in ({}, {"links_or_reparse_points": 0, "state": "NOT_OBSERVED"},
                        {"links_or_reparse_points": 0, "excluded_names": 1}):
            simulated = {**row, **changed}
            with self.subTest(row=simulated), patch.object(inventory.sys, "platform", "win32"), \
                 patch.object(inventory, "REAL_LAPTOP_SCAN_HELD", False), \
                 patch.object(inventory, "scan_root", return_value=simulated), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(inventory.main([]), 1)


if __name__ == "__main__":
    unittest.main()
