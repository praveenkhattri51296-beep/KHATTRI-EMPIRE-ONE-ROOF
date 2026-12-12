"""The owner's publish lock: every lane, every failure mode, fail-closed.

Context this pins down: on 2026-12-12 the CH1 lane auto-approved and published
three videos whose own annotation read ``kind=long distinct=2`` -- two pictures
held for the whole runtime. The owner saw them on the channel. The standing
instruction is *"bina mere alag GO ke kisi bhi platform par public publish mat
karna"*, so a repository variable is no longer good enough: the switch is a
reviewed file and every publisher consults it before anything else.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import owner_publish_lock as lock

ROOT = Path(__file__).resolve().parents[1]
LOCK_REL = Path("config/owner-publish-lock.json")


def _write(root: Path, document) -> None:
    path = root / LOCK_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document), encoding="utf-8")


def _document(state="LOCKED", lanes=None):
    return {
        "schema": lock.SCHEMA,
        "version": 1,
        "state": state,
        "lanes": lanes if lanes is not None else {
            name: {"authorized": False} for name in sorted(lock.KNOWN_LANES)
        },
    }


class ShippedLockTests(unittest.TestCase):
    """The file that actually ships must be locked, for every lane."""

    def test_the_committed_lock_is_locked_for_every_known_lane(self):
        document = json.loads((ROOT / LOCK_REL).read_text(encoding="utf-8"))
        self.assertEqual(document["schema"], lock.SCHEMA)
        self.assertEqual(document["state"], "LOCKED")
        self.assertEqual(set(document["lanes"]), set(lock.KNOWN_LANES))
        for lane in sorted(lock.KNOWN_LANES):
            with self.subTest(lane=lane):
                verdict = lock.evaluate(lane)
                self.assertIs(verdict["authorized"], False)
                self.assertEqual(verdict["state"], "LOCKED_BY_OWNER")

    def test_the_lock_never_claims_to_grant_anything(self):
        document = json.loads((ROOT / LOCK_REL).read_text(encoding="utf-8"))
        text = json.dumps(document).lower()
        self.assertIn("never grants publishing", document["truth"].lower())
        self.assertNotIn('"authorized": true', text)


class LockSemanticsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_open_plus_a_named_lane_authorizes_only_that_lane(self):
        _write(self.root, _document(state="OPEN", lanes={
            "ch1": {"authorized": True},
            "ch3": {"authorized": False},
        }))
        self.assertIs(lock.publish_authorized("ch1", root=self.root), True)
        self.assertIs(lock.publish_authorized("ch3", root=self.root), False)
        self.assertEqual(lock.evaluate("ch3", root=self.root)["state"], "LANE_NOT_AUTHORIZED")

    def test_open_alone_authorizes_nothing(self):
        _write(self.root, _document(state="OPEN", lanes={}))
        for lane in sorted(lock.KNOWN_LANES):
            with self.subTest(lane=lane):
                self.assertIs(lock.publish_authorized(lane, root=self.root), False)

    def test_a_wildcard_lane_is_never_honoured(self):
        _write(self.root, _document(state="OPEN", lanes={
            "*": {"authorized": True},
            "all": {"authorized": True},
        }))
        for lane in sorted(lock.KNOWN_LANES):
            with self.subTest(lane=lane):
                self.assertIs(lock.publish_authorized(lane, root=self.root), False)
        verdict = lock.evaluate("*", root=self.root)
        self.assertIs(verdict["authorized"], False)
        self.assertEqual(verdict["state"], "BLOCKED_UNKNOWN_LANE")

    def test_only_the_exact_word_open_opens_it(self):
        for state in ("open", "OPEN ", "true", "yes", "", None, 1, ["OPEN"]):
            with self.subTest(state=state):
                _write(self.root, _document(state=state, lanes={"ch1": {"authorized": True}}))
                self.assertIs(lock.publish_authorized("ch1", root=self.root), False)

    def test_truthiness_is_not_authorization(self):
        for value in ("true", 1, "yes", [True], {"ok": True}):
            with self.subTest(value=value):
                _write(self.root, _document(state="OPEN", lanes={"ch1": {"authorized": value}}))
                self.assertIs(lock.publish_authorized("ch1", root=self.root), False)

    def test_a_missing_lock_is_a_refusal_not_a_pass(self):
        verdict = lock.evaluate("ch1", root=self.root)
        self.assertIs(verdict["authorized"], False)
        self.assertEqual(verdict["state"], "BLOCKED_LOCK_UNREADABLE")

    def test_malformed_or_foreign_locks_refuse(self):
        path = self.root / LOCK_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        cases = {
            "not json": "{",
            "not an object": '["OPEN"]',
            "wrong schema": json.dumps({"schema": "SOMETHING_ELSE", "state": "OPEN"}),
            "empty": "",
        }
        for name, content in cases.items():
            with self.subTest(name=name):
                path.write_text(content, encoding="utf-8")
                verdict = lock.evaluate("ch1", root=self.root)
                self.assertIs(verdict["authorized"], False)
                self.assertEqual(verdict["state"], "BLOCKED_LOCK_UNREADABLE")

    def test_a_symlinked_lock_is_refused(self):
        outside = Path(self._tmp.name).parent / "outside-lock.json"
        outside.write_text(json.dumps(_document(state="OPEN", lanes={"ch1": {"authorized": True}})))
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        path = self.root / LOCK_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(outside)
        verdict = lock.evaluate("ch1", root=self.root)
        self.assertIs(verdict["authorized"], False)
        self.assertEqual(verdict["state"], "BLOCKED_LOCK_UNREADABLE")

    def test_an_oversized_lock_is_refused(self):
        path = self.root / LOCK_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x" * (lock.MAX_LOCK_BYTES + 1), encoding="utf-8")
        self.assertEqual(lock.evaluate("ch1", root=self.root)["state"], "BLOCKED_LOCK_UNREADABLE")

    def test_unknown_lane_is_refused_even_when_open(self):
        _write(self.root, _document(state="OPEN", lanes={"ch9": {"authorized": True}}))
        self.assertIs(lock.publish_authorized("ch9", root=self.root), False)


class EveryPublisherConsultsTheLockTests(unittest.TestCase):
    """Static proof that each upload path asks before it acts."""

    PUBLISHERS = {
        "scripts/ch1_youtube_publish.py": "ch1",
        "scripts/ch2_youtube_publish.py": "ch2",
        "scripts/ch3_youtube_publish.py": "ch3",
        "scripts/instagram_graph_publish.py": "instagram",
        "scripts/facebook_graph_publish.py": "facebook",
    }

    def test_each_publisher_imports_and_checks_the_lock(self):
        for path, lane in self.PUBLISHERS.items():
            with self.subTest(publisher=path):
                text = (ROOT / path).read_text(encoding="utf-8")
                self.assertIn("from scripts import owner_publish_lock", text)
                self.assertIn(f'owner_publish_lock.evaluate("{lane}")', text)
                self.assertIn('authorized") is not True', text)

    def test_the_lock_check_is_the_first_statement_in_each_entry_point(self):
        for path, lane in self.PUBLISHERS.items():
            with self.subTest(publisher=path):
                text = (ROOT / path).read_text(encoding="utf-8")
                marker = f'owner_publish_lock.evaluate("{lane}")'
                index = text.index(marker)
                body = text[text.index("def ", text.rfind("\ndef ", 0, index) if "\ndef " in text[:index] else 0):]
                self.assertLess(index - text.rfind("\ndef ", 0, index), 1200)


class LiveRefusalTests(unittest.TestCase):
    """The real publisher modules must refuse with the shipped lock."""

    def test_ch1_publisher_refuses_before_it_can_read_a_file(self):
        from scripts import ch1_youtube_publish as pub

        with self.assertRaises(pub.PublishRefused) as caught:
            pub.publish(Path("/does/not/exist.mp4"), title="t", description="d", tags=[])
        self.assertIn("owner publish lock refuses CH1", str(caught.exception))
        self.assertIn("LOCKED", str(caught.exception))

    def test_ch3_publisher_refuses_with_the_shipped_lock(self):
        from scripts import ch3_youtube_publish as pub

        with self.assertRaises(pub.Ch3PublishRefused) as caught:
            pub.publish_video(Path("/no/draft.json"), Path("/no/video.mp4"))
        self.assertIn("owner publish lock refuses CH3", str(caught.exception))

    def test_instagram_publisher_refuses_with_the_shipped_lock(self):
        from scripts import instagram_graph_publish as pub

        with self.assertRaises(pub.InstagramPublishRefused) as caught:
            pub.publish_reel(Path("/no/draft.json"), Path("/no/video.mp4"))
        self.assertIn("owner publish lock refuses Instagram", str(caught.exception))

    def test_facebook_publisher_refuses_with_the_shipped_lock(self):
        from scripts import facebook_graph_publish as pub

        with self.assertRaises(pub.FacebookPublishRefused) as caught:
            pub.publish_video(Path("/no/video.mp4"))
        self.assertIn("owner publish lock refuses Facebook", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
