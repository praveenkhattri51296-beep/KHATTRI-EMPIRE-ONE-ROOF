"""The hygiene gate is the repo's own spine: it must pass and it must be strict."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import hygiene_gate as hg  # noqa: E402


class HygieneGateTests(unittest.TestCase):
    def test_it_passes_on_this_tree(self):
        self.assertEqual(hg.main(), 0, "hygiene gate must be green")

    def test_retired_paths_are_still_declared(self):
        self.assertTrue(hg.RETIRED_PATHS, "a gate with no rules is not a gate")

    def test_every_retired_path_is_repo_relative(self):
        for rel in hg.RETIRED_PATHS:
            with self.subTest(rel=rel):
                self.assertFalse(str(rel).startswith("/"))
                self.assertNotIn("..", str(rel))

    def test_allowed_zips_are_named_not_wildcarded(self):
        for entry in hg.ALLOWED_ZIPS:
            self.assertNotEqual(entry, "*", "a wildcard allowlist allows everything")

    def test_report_written_when_it_runs(self):
        hg.main()
        self.assertTrue(hg.REPORT.is_file())
        doc = json.loads(hg.REPORT.read_text(encoding="utf-8"))
        self.assertIsInstance(doc, dict)

    def test_loading_a_missing_file_is_an_error_not_a_silent_pass(self):
        with self.assertRaises((FileNotFoundError, ValueError, OSError)):
            hg.load("reports/definitely-not-here.json")


if __name__ == "__main__":
    unittest.main()
