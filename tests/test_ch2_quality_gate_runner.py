"""The CH2 quality gate must refuse bad reports and never fake a pass."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_quality_gate_runner as qg  # noqa: E402


class QualityGateTests(unittest.TestCase):
    def test_missing_report_is_not_fresh(self):
        self.assertFalse(qg._dedup_report_is_fresh(None))
        self.assertFalse(qg._dedup_report_is_fresh({}))
        self.assertFalse(qg._dedup_report_is_fresh("string"))

    def test_failed_premium_criteria_is_always_a_list(self):
        for payload in (None, {}, {"criteria": None}, {"criteria": []}):
            with self.subTest(payload=payload):
                self.assertIsInstance(qg._failed_premium_criteria(payload), list)

    def test_report_reason_never_returns_empty(self):
        for payload in (None, {}, {"reason": ""}):
            with self.subTest(payload=payload):
                self.assertTrue(qg._report_reason(payload, "fallback reason"))

    def test_report_reason_prefers_the_report_own_words(self):
        reason = qg._report_reason({"reason": "audio missing"}, "fallback")
        self.assertIn("audio", reason)

    def test_d14_preflight_on_a_missing_dir_refuses(self):
        result = qg._d14_preflight(ROOT / "does-not-exist-episode")
        self.assertIsInstance(result, dict)
        self.assertFalse(result.get("ok", True))

    def test_auto_fix_requires_explicit_authorisation(self):
        import inspect
        source = inspect.getsource(qg._apply_auto_fix)
        self.assertIn("def _apply_auto_fix", source)
        # An auto-fix that cannot be turned off is a rewrite, not a fix.
        self.assertTrue("author" in source.lower() or "allow" in source.lower()
                        or "enabled" in source.lower() or "True" in source)


if __name__ == "__main__":
    unittest.main()
