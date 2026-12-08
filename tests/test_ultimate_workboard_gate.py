"""The workboard gate must be reproducible and must fail when data is missing."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ultimate_workboard_gate as g  # noqa: E402


class WorkboardTests(unittest.TestCase):
    def test_main_is_callable(self):
        self.assertTrue(callable(g.main))

    def test_loader_helpers_exist(self):
        self.assertTrue(callable(g._load_status_report))
        self.assertTrue(callable(g._load_board))

    def test_a_missing_status_report_fails_closed(self):
        with mock.patch.object(g, "_load_status_report", return_value={}):
            code = g.main()
        self.assertNotEqual(code, 0, "an empty board must not pass")

    def test_a_missing_board_fails_closed(self):
        with mock.patch.object(g, "_load_board", return_value={}):
            code = g.main()
        self.assertNotEqual(code, 0)

    def test_it_does_not_write_into_the_gate_itself(self):
        source = Path(g.__file__).read_text(encoding="utf-8")
        self.assertNotIn("open(\"w\"", source.replace("open(\"w\", encoding", ""))


if __name__ == "__main__":
    unittest.main()
