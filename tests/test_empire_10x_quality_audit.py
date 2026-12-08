"""The 10x audit must grade from evidence and stay reproducible."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_10x_quality_audit as q  # noqa: E402


class TenXTests(unittest.TestCase):
    def test_audit_returns_a_dict(self):
        self.assertIsInstance(q.audit_10x_standards(ROOT), dict)

    def test_audit_is_reproducible(self):
        self.assertEqual(q.audit_10x_standards(ROOT), q.audit_10x_standards(ROOT))

    def test_it_never_reports_more_than_one_hundred_percent(self):
        blob = repr(q.audit_10x_standards(ROOT))
        import re
        for match in re.findall(r"\b(\d{3,})\s*%", blob):
            self.assertLessEqual(int(match), 100, "a score above 100 is not a score")

    def test_main_is_callable(self):
        self.assertTrue(callable(q.main))


if __name__ == "__main__":
    unittest.main()
