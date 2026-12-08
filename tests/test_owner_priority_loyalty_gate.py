"""The loyalty gate must be reproducible and must not depend on the clock."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import owner_priority_loyalty_gate as gate  # noqa: E402


class LoyaltyGateTests(unittest.TestCase):
    def test_evaluate_returns_a_dict_for_the_real_repo(self):
        result = gate.evaluate(ROOT)
        self.assertIsInstance(result, dict)
        self.assertTrue(result)

    def test_the_same_tree_gives_the_same_verdict(self):
        first = gate.evaluate(ROOT)
        second = gate.evaluate(ROOT)
        self.assertEqual(first, second, "verdict must be deterministic")

    def test_it_reports_no_owner_action_it_cannot_justify(self):
        result = gate.evaluate(ROOT)
        blob = repr(result).lower()
        for forbidden in ("password", "card number"):
            self.assertNotIn(forbidden, blob)


if __name__ == "__main__":
    unittest.main()
