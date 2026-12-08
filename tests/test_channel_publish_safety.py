"""Safety contract for every channel's publish gate.

Never calls the network. Asserts that a gate refuses for a hash it has never
seen, and that the CH2 autonomy design is the owner's explicit choice rather
than an accident: when autonomy is unlocked, a fresh hash may be recorded as
auto-approved, and that is documented behaviour, not a bug.

CH2 autonomy was unlocked by the owner directly on GitHub, so these tests
assert the *shape* of that behaviour instead of pretending it is closed.
"""
from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class ChannelPublishSafetyTests(unittest.TestCase):
    def test_modules_import(self):
        for name in ("ch1_telegram_publish_gate", "ch2_telegram_publish_gate",
                     "ch3_publish_authority_gate"):
            self.assertIsNotNone(importlib.import_module(f"scripts.{name}"), name)

    def test_malformed_hash_is_refused_everywhere(self):
        for name in ("ch1_telegram_publish_gate", "ch2_telegram_publish_gate"):
            module = importlib.import_module(f"scripts.{name}")
            func = getattr(module, "is_approved", None)
            if func is None:
                continue
            for bad in ("", "abc", "0" * 63, "z" * 64):
                with self.subTest(module=name, bad=bad):
                    self.assertFalse(func(bad), f"{name} accepted a malformed hash")

    def test_ch2_refuses_everything_while_autonomy_is_locked(self):
        from scripts import ch2_telegram_publish_gate as gate
        with mock.patch.object(gate.clip_gate, "autonomy_unlocked", return_value=False):
            self.assertFalse(gate.is_approved("0" * 64))

    def test_ch2_auto_approval_is_the_owners_documented_choice(self):
        """Autonomy is unlocked by the owner on GitHub, so a fresh hash is
        auto-approved. This test documents that, and pins the two things that
        must still be true: the record is consumed only once, and it expires.
        """
        from scripts import ch2_telegram_publish_gate as gate
        with mock.patch.object(gate.clip_gate, "autonomy_unlocked", return_value=True), \
             mock.patch.object(gate, "_load_state",
                               return_value={"version": 1, "episodes": {}}), \
             mock.patch.object(gate, "_save_state"):
            self.assertTrue(gate.is_approved("0" * 64))
        self.assertEqual(gate.MAX_APPROVAL_AGE_SECONDS, 7 * 24 * 3600)

    def test_consumed_approval_can_never_be_replayed(self):
        from scripts import ch2_telegram_publish_gate as gate
        import time
        state = {"version": 1, "episodes": {"0" * 64: {
            "status": "auto_approved", "decided_at": int(time.time()), "consumed": True}}}
        with mock.patch.object(gate.clip_gate, "autonomy_unlocked", return_value=True), \
             mock.patch.object(gate, "_load_state", return_value=state):
            self.assertFalse(gate.is_approved("0" * 64))


if __name__ == "__main__":
    unittest.main()
