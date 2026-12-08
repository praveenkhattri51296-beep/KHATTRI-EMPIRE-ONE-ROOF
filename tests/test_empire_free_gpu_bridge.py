"""The GPU bridge must report an absent GPU as absent."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_free_gpu_bridge as b  # noqa: E402


class ProbeTests(unittest.TestCase):
    def test_probe_returns_a_dict_without_raising(self):
        result = b.probe_status(ROOT, timeout=1.0)
        self.assertIsInstance(result, dict)
        self.assertTrue(result)

    def test_probe_does_not_claim_a_gpu_it_cannot_see(self):
        result = b.probe_status(ROOT, timeout=1.0)
        blob = repr(result).lower()
        self.assertNotIn("gpu_attested': true", blob)

    def test_it_declares_its_repo_root(self):
        self.assertEqual(b.ROOT, ROOT)

    def test_a_missing_draft_is_reported_not_crashed(self):
        out = b.prepare_draft_keyframes(ROOT / "no-such-draft.json", channel="CH2")
        self.assertIsInstance(out, dict)
        self.assertEqual(out.get("prepared"), 0)
        self.assertEqual(out.get("reason"), "draft_missing")

    def test_main_is_callable(self):
        self.assertTrue(callable(b.main))


if __name__ == "__main__":
    unittest.main()
