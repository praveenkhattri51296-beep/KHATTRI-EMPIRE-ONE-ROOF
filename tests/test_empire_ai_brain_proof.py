"""The AI proof must report an outage as an outage."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_ai_brain_proof as bp  # noqa: E402


class BrainProofTests(unittest.TestCase):
    def test_no_answer_is_not_success(self):
        with mock.patch.object(bp.adapter, "generate",
                               return_value={"text": "", "provider": None}):
            with mock.patch.object(sys, "argv", ["x"]):
                self.assertEqual(bp.main(), 1)

    def test_real_answer_exits_zero(self):
        with mock.patch.object(bp.adapter, "generate",
                               return_value={"text": "GREEN", "provider": "github_models"}):
            with mock.patch.object(sys, "argv", ["x"]):
                self.assertEqual(bp.main(), 0)

    def test_exception_is_recorded_not_raised(self):
        with mock.patch.object(bp.adapter, "generate", side_effect=RuntimeError("boom")):
            with mock.patch.object(sys, "argv", ["x"]):
                self.assertEqual(bp.main(), 1)

    def test_report_declares_no_new_secret(self):
        source = Path(bp.__file__).read_text()
        self.assertIn('"new_secret_required": False', source)

    def test_provider_states_come_from_the_adapter(self):
        states = bp.provider_states()
        self.assertIsInstance(states, list)
        self.assertTrue(states)
        self.assertTrue(all("id" in row for row in states))


if __name__ == "__main__":
    unittest.main()
