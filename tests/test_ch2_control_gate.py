"""The CH2 control gate has to be reproducible and fail closed."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_control_gate as g  # noqa: E402


class ControlGateTests(unittest.TestCase):
    def test_evaluate_returns_report_and_failures(self):
        report, failures = g.evaluate(ROOT)
        self.assertIsInstance(report, dict)
        self.assertIsInstance(failures, list)

    def test_it_is_deterministic_apart_from_the_clock(self):
        """The report timestamp is the only field allowed to move."""
        def strip(report):
            return {k: v for k, v in report.items()
                    if not k.lower().endswith(("_at", "_utc", "timestamp"))}
        first, f1 = g.evaluate(ROOT)
        second, f2 = g.evaluate(ROOT)
        self.assertEqual(strip(first), strip(second))
        self.assertEqual(f1, f2)

    def test_required_checkpoints_are_declared(self):
        self.assertTrue(g.REQUIRED_CHECKPOINT_IDS)

    def test_every_required_checkpoint_is_a_non_empty_string(self):
        for cid in g.REQUIRED_CHECKPOINT_IDS:
            with self.subTest(cid=cid):
                self.assertIsInstance(cid, str)
                self.assertTrue(cid.strip())

    def test_report_path_is_inside_the_repo(self):
        self.assertEqual(g.REPORT.parent, g.ROOT / "reports")

    def test_a_missing_report_file_raises_rather_than_passing(self):
        """Fail closed: a gate that silently returns {} would report a pass."""
        with self.assertRaises((OSError, FileNotFoundError)):
            g._load(ROOT / "definitely-absent.json")

    def test_a_broken_report_file_raises_rather_than_passing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{nope")
            with self.assertRaises(ValueError):
                g._load(bad)


if __name__ == "__main__":
    unittest.main()
