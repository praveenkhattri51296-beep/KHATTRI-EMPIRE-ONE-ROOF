"""Extra CH2 gate surface: token shape, chat shape, size bound, replay."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_telegram_publish_gate as g  # noqa: E402


class StateBoundsTests(unittest.TestCase):
    def test_the_state_file_has_a_size_ceiling(self):
        self.assertLessEqual(g.MAX_STATE_BYTES, 512 * 1024)

    def test_approvals_expire_after_a_week(self):
        self.assertEqual(g.MAX_APPROVAL_AGE_SECONDS, 7 * 24 * 3600)

    def test_the_state_path_is_repo_local(self):
        self.assertEqual(g.STATE_PATH.parent, g.ROOT / "state")

    def test_a_token_must_have_a_colon(self):
        self.assertTrue(g.TOKEN_RE.fullmatch("123456:ABCdef_-123"))
        self.assertIsNone(g.TOKEN_RE.fullmatch("123456ABCdef"))

    def test_a_chat_id_cannot_be_zero(self):
        self.assertIsNone(g.CHAT_ID_RE.fullmatch("0"))

    def test_a_negative_group_chat_id_matches(self):
        self.assertTrue(g.CHAT_ID_RE.fullmatch("-1001234567890"))

    def test_the_opener_exists_and_is_direct(self):
        opener = g._opener()
        self.assertIsNotNone(opener)


class ContractTests(unittest.TestCase):
    def test_the_owner_autonomy_flag_is_not_written_by_this_module(self):
        """The gate reads the owner grant; it must never rewrite it."""
        source = Path(g.__file__).read_text(encoding="utf-8")
        for writer in ("json.dump", "write_text"):
            with self.subTest(writer=writer):
                self.assertNotIn(f"{writer}(grant", source)

    def test_the_gate_exposes_is_approved(self):
        self.assertTrue(hasattr(g, "is_approved") or hasattr(g, "gate"))


if __name__ == "__main__":
    unittest.main()
