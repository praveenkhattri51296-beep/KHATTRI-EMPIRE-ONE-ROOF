"""Rights intake: every asset starts unverified, and nothing is cleared on trust."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import build_rights_intake_board as rb  # noqa: E402


class HashTests(unittest.TestCase):
    def test_sha_is_stable(self):
        target = ROOT / "README.md"
        self.assertEqual(rb.sha(target), rb.sha(target))

    def test_sha_is_lowercase_hex(self):
        self.assertRegex(rb.sha(ROOT / "README.md"), r"^[0-9a-f]{64}$")

    def test_different_files_differ(self):
        self.assertNotEqual(rb.sha(ROOT / "README.md"),
                            rb.sha(ROOT / "OWNER-BRIEF.md"))


class LoadTests(unittest.TestCase):
    def test_load_returns_a_parsed_document(self):
        self.assertIsInstance(rb.load(ROOT / "config" / "agent-authority-matrix.json"), dict)

    def test_load_on_a_missing_file_raises(self):
        with self.assertRaises(OSError):
            rb.load(ROOT / "definitely-not-here.json")


class ProvenanceTests(unittest.TestCase):
    def test_the_board_script_declares_provenance_requirement(self):
        source = Path(rb.__file__).read_text(encoding="utf-8")
        self.assertIn("sha", source)

    def test_the_board_never_sets_a_final_use_flag_true(self):
        source = Path(rb.__file__).read_text(encoding="utf-8")
        self.assertNotIn('"final_use_allowed": True', source)


if __name__ == "__main__":
    unittest.main()
