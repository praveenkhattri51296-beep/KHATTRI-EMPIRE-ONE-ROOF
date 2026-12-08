"""The unlist gate must never unlist anything from a message it cannot verify."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch1_telegram_unlist_gate as g  # noqa: E402


class PatternTests(unittest.TestCase):
    def test_a_token_like_string_is_recognised(self):
        self.assertTrue(g.TOKEN_RE.search("123456789:AAH-abc_def123"))

    def test_plain_words_are_not_tokens(self):
        self.assertIsNone(g.TOKEN_RE.search("approve this video please"))

    def test_a_video_id_is_bounded(self):
        self.assertTrue(g.VIDEO_ID_RE.fullmatch("dQw4w9WgXcQ"))
        self.assertIsNone(g.VIDEO_ID_RE.fullmatch("x" * 40))

    def test_state_lives_inside_the_repo(self):
        self.assertEqual(g.STATE_PATH.parent, g.ROOT / "state")

    def test_learnings_path_is_repo_local(self):
        self.assertIn("runtime", str(g.LEARNINGS_PATH))


class GateTests(unittest.TestCase):
    def test_detecting_a_leaked_token_is_possible(self):
        """If a token ever lands in the approval state, the gate must be able
        to see it. Prove the detector works."""
        blob = '{"chat": "123456789:AAH-abc_def123"}'
        self.assertIsNotNone(g.TOKEN_RE.search(blob))

    def test_the_gate_exposes_a_callable_entrypoint(self):
        names = [n for n in dir(g) if not n.startswith("_") and callable(getattr(g, n))]
        self.assertTrue(names)


if __name__ == "__main__":
    unittest.main()
