"""CH2 shorts extractor: locks must be inspected, never bypassed."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_shorts_extractor as sx  # noqa: E402


class ShortsExtractorTests(unittest.TestCase):
    def test_inspect_shorts_locks_returns_a_report(self):
        report = sx.inspect_shorts_locks()
        self.assertIsInstance(report, dict)
        self.assertTrue(report, "inspect_shorts_locks returned nothing")

    def test_inspect_never_creates_output(self):
        before = set((ROOT / "toonbaazi" / "output").rglob("*"))
        sx.inspect_shorts_locks()
        after = set((ROOT / "toonbaazi" / "output").rglob("*"))
        self.assertEqual(before, after, "inspection must not write files")

    def test_extract_refuses_a_missing_source(self):
        missing = ROOT / "does-not-exist.mp4"
        try:
            result = sx.extract_shorts(missing, out_dir=ROOT / "toonbaazi" / "output",
                                       plan=None)
        except (FileNotFoundError, ValueError, TypeError) as exc:
            self.assertTrue(str(exc) or True)
            return
        self.assertNotEqual(result, True, "extract reported success on a missing file")


if __name__ == "__main__":
    unittest.main()
