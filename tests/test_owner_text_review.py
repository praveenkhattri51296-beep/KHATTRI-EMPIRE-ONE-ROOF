import tempfile
import unittest
from pathlib import Path

import scripts.owner_text_review as r


class OwnerTextReviewTests(unittest.TestCase):
    def test_only_owner_chat_and_exact_grammar(self):
        self.assertIsNotNone(r.parse_reply("accept CH2 ep01-a", "111", "111"))
        self.assertIsNone(r.parse_reply("accept CH2 ep01-a", "999", "111"))
        self.assertIsNone(r.parse_reply("accept CH2", "111", "111"))
        self.assertIsNone(r.parse_reply("accept CH9 x", "111", "111"))
        self.assertIsNone(r.parse_reply("accept CH2 ../etc", "111", "111"))
        self.assertIsNone(r.parse_reply("accept CH2 a b", "111", "111"))
        self.assertIsNone(r.parse_reply("accept CH2 x", "111", ""))

    def test_accept_records_grant_without_publishing(self):
        with tempfile.TemporaryDirectory() as tmp:
            drafts = Path(tmp) / "drafts"
            (drafts / "d1").mkdir(parents=True)
            old = dict(r.CHANNEL_DRAFT_ROOTS)
            r.CHANNEL_DRAFT_ROOTS["CH3"] = drafts
            try:
                out = r.apply(r.Command("accept", "CH3", "d1"), Path(tmp) / "state")
                self.assertTrue(out["ok"])
                self.assertFalse(out["publishes_now"])
                self.assertTrue((drafts / "d1").is_dir())
            finally:
                r.CHANNEL_DRAFT_ROOTS.clear()
                r.CHANNEL_DRAFT_ROOTS.update(old)

    def test_decline_deletes_only_that_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            drafts = Path(tmp) / "drafts"
            (drafts / "d1").mkdir(parents=True)
            (drafts / "keep").mkdir()
            old = dict(r.CHANNEL_DRAFT_ROOTS)
            r.CHANNEL_DRAFT_ROOTS["FACEBOOK"] = drafts
            try:
                out = r.apply(r.Command("decline", "FACEBOOK", "d1"), Path(tmp) / "state")
                self.assertTrue(out["ok"])
                self.assertTrue(out["new_draft_needed"])
                self.assertFalse((drafts / "d1").exists())
                self.assertTrue((drafts / "keep").is_dir())
            finally:
                r.CHANNEL_DRAFT_ROOTS.clear()
                r.CHANNEL_DRAFT_ROOTS.update(old)

    def test_unknown_draft_is_refused(self):
        out = r.apply(r.Command("decline", "CH2", "does-not-exist"), Path(tempfile.mkdtemp()))
        self.assertFalse(out["ok"])


if __name__ == "__main__":
    unittest.main()
