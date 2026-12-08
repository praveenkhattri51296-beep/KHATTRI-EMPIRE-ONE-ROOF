"""The Toonbaazi canon audit must pass on the real repo and refuse a broken one."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import toonbaazi_validate as tv  # noqa: E402


class RealRepoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = __import__("autopilot.toonbaazi", fromlist=["audit"]).audit(ROOT)

    def test_the_real_canon_passes(self):
        self.assertTrue(self.result["ok"], self.result["errors"])

    def test_twelve_episodes_are_declared(self):
        self.assertEqual(self.result["episodes"], 12)

    def test_nine_drive_sources_are_tracked(self):
        self.assertEqual(self.result["drive_sources"], 9)

    def test_every_group_reports_zero_errors(self):
        for group, errors in self.result["groups"].items():
            with self.subTest(group=group):
                self.assertEqual(errors, [])

    def test_the_ep01_digest_is_a_sha256(self):
        self.assertRegex(self.result["ep01_package_digest"], r"^[0-9a-f]{64}$")


class CliTests(unittest.TestCase):
    def test_json_mode_exits_zero(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(tv.main(["--json"]), 0)
        self.assertTrue(json.loads(out.getvalue())["ok"])

    def test_human_mode_prints_pass(self):
        out = io.StringIO()
        with redirect_stdout(out):
            tv.main([])
        self.assertIn("PASS", out.getvalue())


class BrokenCanonTests(unittest.TestCase):
    def test_a_missing_canon_root_does_not_report_pass(self):
        """Fail closed: with no canon at all the audit must not claim success.

        It currently raises FileNotFoundError rather than returning ok=True,
        which is still a refusal -- recorded here so the behaviour is pinned.
        """
        from autopilot.toonbaazi import audit
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises((FileNotFoundError, OSError, KeyError)):
                result = audit(Path(tmp))
                self.assertFalse(result["ok"])

    def test_a_missing_root_never_returns_ok_true(self):
        from autopilot.toonbaazi import audit
        with tempfile.TemporaryDirectory() as tmp:
            try:
                result = audit(Path(tmp))
            except (FileNotFoundError, OSError, KeyError):
                return  # raising is the safe outcome
            self.assertFalse(result["ok"], "a missing canon must never report PASS")


if __name__ == "__main__":
    unittest.main()
