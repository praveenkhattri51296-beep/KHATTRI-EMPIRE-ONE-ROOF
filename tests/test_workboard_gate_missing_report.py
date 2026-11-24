import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import ultimate_workboard_gate


class MissingWorkboardReportTests(unittest.TestCase):
    def test_missing_ignored_report_returns_structured_block_without_regeneration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = io.StringIO()
            with patch.object(ultimate_workboard_gate, "ROOT", root), \
                    patch.object(ultimate_workboard_gate, "P", root / "config/ultimate-master-workboard.json"), \
                    contextlib.redirect_stdout(output):
                result = ultimate_workboard_gate.main()
            self.assertFalse((root / "reports/ultimate-status.json").exists())
        report = json.loads(output.getvalue())
        self.assertEqual(result, 1)
        self.assertFalse(report["ok"])
        self.assertEqual(report["failures"], ["current ultimate-status report is missing, unsafe, oversized, or invalid"])
        self.assertIn("without regenerating reports", report["truth"])
        self.assertNotIn(temp, output.getvalue())

    def test_malformed_or_symlink_status_fails_closed(self):
        for mode in ("malformed", "symlink"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                report_dir = root / "reports"
                report_dir.mkdir()
                status = report_dir / "ultimate-status.json"
                if mode == "malformed":
                    status.write_text("{invalid", encoding="utf-8")
                else:
                    target = report_dir / "target.json"
                    target.write_text("{}", encoding="utf-8")
                    try:
                        status.symlink_to(target)
                    except (OSError, NotImplementedError):
                        self.skipTest("symlinks unavailable on this platform")
                output = io.StringIO()
                with patch.object(ultimate_workboard_gate, "ROOT", root), \
                        patch.object(ultimate_workboard_gate, "P", root / "config/ultimate-master-workboard.json"), \
                        contextlib.redirect_stdout(output):
                    result = ultimate_workboard_gate.main()
                self.assertEqual(result, 1)
                self.assertFalse(json.loads(output.getvalue())["ok"])


if __name__ == "__main__":
    unittest.main()
