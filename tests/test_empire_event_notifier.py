"""The notifier is the one place that could leak a token into a chat message."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_event_notifier as n  # noqa: E402


class SanitizeTests(unittest.TestCase):
    def test_a_google_oauth_token_is_redacted(self):
        out = n._sanitize("token ya29.a0AfH6SMabcdefghij leaked")
        self.assertNotIn("ya29.", out)

    def test_a_facebook_token_is_redacted(self):
        self.assertNotIn("EAAG", n._sanitize("EAAGabcdefghijklm failed"))

    def test_a_google_refresh_token_is_redacted(self):
        self.assertNotIn("1//", n._sanitize("1//0gAbCdEfGhIj stored"))

    def test_a_github_token_is_redacted(self):
        for prefix in ("ghp_", "ghs_"):
            with self.subTest(prefix=prefix):
                out = n._sanitize(f"{prefix}abcdefghijklmnop")
                self.assertNotIn(prefix, out)

    def test_plain_text_survives(self):
        self.assertIn("render", n._sanitize("render failed on EP01"))

    def test_empty_stays_empty(self):
        self.assertEqual(n._sanitize(""), "")


class PatternTests(unittest.TestCase):
    def test_a_real_shaped_bot_token_matches(self):
        self.assertTrue(n.TOKEN_RE.fullmatch("123456789:AAH-abc_def_Ghijklmnopqrstu"))

    def test_a_short_token_does_not_match(self):
        self.assertIsNone(n.TOKEN_RE.fullmatch("123:abc"))

    def test_a_chat_id_matches(self):
        self.assertTrue(n.CHAT_ID_RE.fullmatch("-1001234567890"))

    def test_a_word_is_not_a_chat_id(self):
        self.assertIsNone(n.CHAT_ID_RE.fullmatch("general"))

    def test_dedup_state_is_repo_local(self):
        self.assertEqual(n.EVENT_DEDUP_STATE_PATH.parent, n.ROOT / "state")

    def test_cooldown_is_six_hours(self):
        self.assertEqual(n.DEFAULT_DEDUP_COOLDOWN_SECONDS, 6 * 3600)


if __name__ == "__main__":
    unittest.main()
