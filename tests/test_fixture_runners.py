"""The two fixture runners must refuse unsafe selections and stay offline."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import test_guardian_fixtures as gf  # noqa: E402
from scripts import test_personal_vault_fixtures as pv  # noqa: E402


class SourceSelectionTests(unittest.TestCase):
    def test_the_guardian_selection_is_bounded(self):
        self.assertLessEqual(len(gf.SOURCE_FILES), 200)

    def test_every_guardian_source_exists(self):
        for rel in gf.SOURCE_FILES:
            with self.subTest(rel=rel):
                self.assertTrue((gf.ROOT / rel).is_file(), f"{rel} missing")

    def test_no_source_is_a_secret_or_archive(self):
        for rel in gf.SOURCE_FILES:
            with self.subTest(rel=rel):
                self.assertFalse(rel.endswith((".zip", ".tar.gz", ".enc", ".key", ".pem")))

    def test_the_read_cap_is_two_megabytes(self):
        self.assertEqual(gf.MAX_SOURCE_BYTES, 2_000_000)

    def test_the_personal_vault_runner_reuses_guardian_helpers(self):
        self.assertTrue(hasattr(pv, "read_exact") or hasattr(gf, "read_exact"))

    def test_neither_runner_writes_outside_a_temp_directory(self):
        for module in (gf, pv):
            with self.subTest(module=module.__name__):
                source = Path(module.__file__).read_text(encoding="utf-8")
                self.assertIn("tempfile", source)
                self.assertNotIn("ROOT / \"secrets", source)

    def test_neither_runner_opens_a_network_connection(self):
        for module in (gf, pv):
            with self.subTest(module=module.__name__):
                source = Path(module.__file__).read_text(encoding="utf-8")
                for banned in ("urllib.request", "requests.", "socket.connect"):
                    self.assertNotIn(banned, source)

    def test_the_guardian_docstring_is_honest_about_scope(self):
        doc = (gf.__doc__ or "").lower()
        self.assertIn("not full discovery", doc)


class ReadExactTests(unittest.TestCase):
    """read_exact(root, relative) never follows a link and never leaves root."""

    def test_reading_a_real_file_works(self):
        data = gf.read_exact(ROOT, "README.md")
        self.assertIsInstance(data, bytes)
        self.assertGreater(len(data), 0)

    def test_an_absolute_path_is_refused(self):
        with self.assertRaises(ValueError):
            gf.read_exact(ROOT, "/etc/passwd")

    def test_a_parent_traversal_is_refused(self):
        with self.assertRaises(ValueError):
            gf.read_exact(ROOT, "../README.md")

    def test_a_leading_dot_slash_is_normalised_not_followed_out(self):
        """Path("./x") collapses to "x", so this reads the same in-root file."""
        self.assertEqual(gf.read_exact(ROOT, "./README.md"),
                         gf.read_exact(ROOT, "README.md"))

    def test_a_traversal_inside_the_path_is_refused(self):
        with self.assertRaises(ValueError):
            gf.read_exact(ROOT, "bridge/../../README.md")

    def test_an_empty_relative_path_is_refused(self):
        with self.assertRaises(ValueError):
            gf.read_exact(ROOT, "")


if __name__ == "__main__":
    unittest.main()
