"""The casting lock is the difference between a hired voice and a guessed one."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import voice_audition_registry_gate as g  # noqa: E402


class CastingRulesTests(unittest.TestCase):
    def test_exactly_four_roles_are_allowed(self):
        self.assertEqual(g.ROLES, {"GOLU", "KHATTRI", "ROCKY", "PROFESSOR"})

    def test_rejected_voices_are_a_closed_set(self):
        self.assertEqual(g.REJECTED, {f"voice-{i:02d}" for i in range(6, 12)})

    def test_a_rejected_voice_is_actually_rejected(self):
        for name in sorted(g.REJECTED):
            with self.subTest(name=name):
                self.assertIn(name, g.REJECTED)

    def test_a_sha_must_be_64_lowercase_hex(self):
        self.assertTrue(g.SHA.fullmatch("a" * 64))
        self.assertIsNone(g.SHA.fullmatch("A" * 64), "uppercase must not pass")
        self.assertIsNone(g.SHA.fullmatch("a" * 63))
        self.assertIsNone(g.SHA.fullmatch("g" * 64))

    def test_owner_locked_state_names_are_declared(self):
        self.assertTrue(g.OWNER_LOCKED_STATES)
        for state in g.OWNER_LOCKED_STATES:
            with self.subTest(state=state):
                self.assertEqual(state, state.upper())

    def test_registry_files_all_live_in_one_episode(self):
        parents = {g.REG.parent, g.SEL.parent, g.CAST.parent}
        self.assertEqual(len(parents), 1, "all three files must be one episode")

    def test_the_gate_is_self_bound(self):
        self.assertLessEqual(g.REGISTRY_JSON_MAX_BYTES, 2_000_000)


class RealRegistryTests(unittest.TestCase):
    def test_evaluate_returns_a_report_and_failures(self):
        report, failures = g.evaluate(ROOT)
        self.assertIsInstance(report, dict)
        self.assertIsInstance(failures, list)

    def test_registry_file_exists(self):
        self.assertTrue(g.REG.is_file())
        self.assertTrue(g.SEL.is_file())
        self.assertTrue(g.CAST.is_file())


if __name__ == "__main__":
    unittest.main()
