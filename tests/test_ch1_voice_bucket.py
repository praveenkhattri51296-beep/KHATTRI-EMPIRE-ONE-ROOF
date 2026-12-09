#!/usr/bin/env python3
"""CH1 voice bucket: three owner-picked takes, CH1 only, and nothing else.

The owner picked three narrator variations (A, B, C) by ear and said a CH1
render must never use another voice. These tests keep that promise honest:
a missing slate, an unpicked slot, a rejected voice, a duplicate, or another
channel's voice all refuse.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts import ch1_voice_bucket as bucket

ROOT = Path(__file__).resolve().parents[1]


def _write(root: Path, voices: dict, **overrides) -> None:
    doc = {
        "schema": "KHATTRI_CH1_VOICE_BUCKET_V1",
        "version": 1,
        "channel": "CH1",
        "scope": "CH1_ONLY",
        "voices": voices,
    }
    doc.update(overrides)
    path = root / bucket.BUCKET_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")


def _slot(voice_id: str, picked: bool = True) -> dict:
    return {"voice_id": voice_id, "owner_picked": picked}


class LiveBucketTests(unittest.TestCase):
    def test_repo_bucket_loads_with_three_slots(self):
        slate = bucket.load_bucket(ROOT)
        self.assertEqual(list(slate), ["A", "B", "C"])
        for slot in ("A", "B", "C"):
            self.assertTrue(slate[slot]["voice_id"])
            self.assertIs(slate[slot]["owner_picked"], True)

    def test_each_slot_resolves_to_its_exact_voice(self):
        self.assertEqual(bucket.voice_for("A", ROOT), "kokoro_onnx:am_onyx")
        self.assertEqual(bucket.voice_for("a", ROOT), "kokoro_onnx:am_onyx")
        self.assertEqual(bucket.voice_for("B", ROOT), "edge_tts:en-US-AndrewMultilingualNeural")

    def test_another_channels_voice_is_not_in_the_bucket(self):
        # CH3's owner-approved voice must not leak into CH1.
        self.assertFalse(bucket.is_bucket_voice("kokoro_onnx:am_michael", ROOT))

    def test_unknown_slot_refuses(self):
        with self.assertRaises(bucket.VoiceBucketError) as caught:
            bucket.voice_for("D", ROOT)
        self.assertEqual(caught.exception.code, "CH1_VOICE_SLOT_UNKNOWN")

    def test_empty_voice_is_never_a_bucket_voice(self):
        self.assertFalse(bucket.is_bucket_voice("", ROOT))
        self.assertFalse(bucket.is_bucket_voice("   ", ROOT))


class BucketRuleTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_missing_bucket_refuses(self):
        with self.assertRaises(bucket.VoiceBucketError) as caught:
            bucket.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_BUCKET_MISSING")

    def test_incomplete_slate_refuses(self):
        _write(self.root, {"A": _slot("v1"), "B": _slot("v2")})
        with self.assertRaises(bucket.VoiceBucketError) as caught:
            bucket.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_BUCKET_INCOMPLETE")

    def test_slot_the_owner_did_not_pick_refuses(self):
        _write(self.root, {"A": _slot("v1"), "B": _slot("v2", picked=False), "C": _slot("v3")})
        with self.assertRaises(bucket.VoiceBucketError) as caught:
            bucket.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_NOT_OWNER_PICKED")

    def test_empty_slot_refuses(self):
        _write(self.root, {"A": _slot(""), "B": _slot("v2"), "C": _slot("v3")})
        with self.assertRaises(bucket.VoiceBucketError) as caught:
            bucket.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_SLOT_EMPTY")

    def test_duplicate_voice_refuses(self):
        _write(self.root, {"A": _slot("v1"), "B": _slot("v1"), "C": _slot("v3")})
        with self.assertRaises(bucket.VoiceBucketError) as caught:
            bucket.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_SLOT_DUPLICATE")

    def test_wrong_channel_refuses(self):
        _write(self.root, {"A": _slot("v1"), "B": _slot("v2"), "C": _slot("v3")}, channel="CH2")
        with self.assertRaises(bucket.VoiceBucketError) as caught:
            bucket.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_BUCKET_WRONG_CHANNEL")

    def test_not_ch1_scoped_refuses(self):
        _write(self.root, {"A": _slot("v1"), "B": _slot("v2"), "C": _slot("v3")},
               scope="SHARED")
        with self.assertRaises(bucket.VoiceBucketError) as caught:
            bucket.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_BUCKET_NOT_CH1_SCOPED")

    def test_owner_rejected_voice_refuses(self):
        prefs = self.root / bucket.PREFERENCES_REL
        prefs.parent.mkdir(parents=True, exist_ok=True)
        prefs.write_text(json.dumps({"rejected_voice_ids": ["voice-06"]}), encoding="utf-8")
        _write(self.root, {"A": _slot("voice-06"), "B": _slot("v2"), "C": _slot("v3")})
        with self.assertRaises(bucket.VoiceBucketError) as caught:
            bucket.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_IS_OWNER_REJECTED")

    def test_valid_slate_loads(self):
        _write(self.root, {"A": _slot("v1"), "B": _slot("v2"), "C": _slot("v3")})
        slate = bucket.load_bucket(self.root)
        self.assertEqual(slate["B"]["voice_id"], "v2")
        self.assertTrue(bucket.is_bucket_voice("v3", self.root))


if __name__ == "__main__":
    unittest.main()
