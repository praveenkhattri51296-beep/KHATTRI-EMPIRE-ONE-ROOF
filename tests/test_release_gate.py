"""The release gate must never let anything through. Every path is a refusal."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ReleaseGateRefusalTests(unittest.TestCase):
    def run_gate(self, env=None):
        import os
        clean = {k: v for k, v in os.environ.items()
                 if k != "ENABLE_PRODUCTION_PUBLISH"}
        clean.update(env or {})
        return subprocess.run([sys.executable, "-B", "scripts/release_gate.py"],
                              cwd=ROOT, capture_output=True, text=True,
                              timeout=120, env=clean)

    def test_it_blocks_with_no_environment_at_all(self):
        done = self.run_gate()
        self.assertEqual(done.returncode, 2)
        self.assertIn("BLOCKED", done.stdout)

    def test_it_blocks_before_the_lock_when_external_publish_is_false(self):
        """config/control-plane.json carries external_publish: false, so the
        first gate that fires is the flag, not the production lock. That is the
        right order: the flag is the owner's, the env var is not."""
        done = self.run_gate({"ENABLE_PRODUCTION_PUBLISH": "I_UNDERSTAND_AND_ENABLE"})
        self.assertEqual(done.returncode, 2)
        self.assertIn("external_publish", done.stdout)

    def test_it_never_reaches_an_upload_even_with_every_switch_thrown(self):
        done = self.run_gate({"ENABLE_PRODUCTION_PUBLISH": "I_UNDERSTAND_AND_ENABLE"})
        self.assertNotIn("uploaded", done.stdout.lower())

    def test_it_never_returns_zero(self):
        for env in ({}, {"ENABLE_PRODUCTION_PUBLISH": "I_UNDERSTAND_AND_ENABLE"},
                    {"ENABLE_PRODUCTION_PUBLISH": "yes"}):
            with self.subTest(env=env):
                self.assertNotEqual(self.run_gate(env).returncode, 0)

    def test_the_slug_argument_does_not_unlock_anything(self):
        done = subprocess.run([sys.executable, "-B", "scripts/release_gate.py",
                               "--slug", "anything"],
                              cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 2)

    def test_it_contains_no_upload_call(self):
        source = (ROOT / "scripts" / "release_gate.py").read_text(encoding="utf-8")
        for forbidden in ("videos.insert", "upload/youtube/v3", "googleapis.com/upload"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
