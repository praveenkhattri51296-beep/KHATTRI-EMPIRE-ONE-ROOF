"""Tests for scripts/ch1_metadata_builder.py -- zero network, deterministic."""
from __future__ import annotations

import sys
import tempfile
import json
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import ch1_metadata_builder as builder


SAMPLE_SCRIPTS_DOC = {
    "topic_id": "gaslighting",
    "topic_title": "Gaslighting",
    "long": {"kind": "long", "title": "Gaslighting", "narration_text": "..."},
    "shorts": [
        {"index": 0, "narration_text": "..."},
        {"index": 1, "narration_text": "..."},
    ],
}

SAMPLE_TOPIC = {
    "id": "gaslighting",
    "hook": "The manipulation tactic that makes you question your own memory.",
    "cta_line": "If this described someone in your life, that is worth sitting with.",
}


class LongMetadataTests(unittest.TestCase):
    def test_title_contains_topic_and_hook(self):
        meta = builder.build_long_metadata("Gaslighting", "gaslighting",
                                            SAMPLE_TOPIC["hook"], SAMPLE_TOPIC["cta_line"])
        self.assertIn("Gaslighting", meta["title"])

    def test_title_respects_max_length(self):
        long_hook = "x" * 500
        meta = builder.build_long_metadata("Gaslighting", "gaslighting", long_hook, "cta")
        self.assertLessEqual(len(meta["title"]), builder.MAX_TITLE_CHARS)

    def test_description_contains_cta(self):
        meta = builder.build_long_metadata("Gaslighting", "gaslighting",
                                            SAMPLE_TOPIC["hook"], SAMPLE_TOPIC["cta_line"])
        self.assertIn(SAMPLE_TOPIC["cta_line"], meta["description"])

    def test_tags_include_base_tags_and_topic(self):
        meta = builder.build_long_metadata("Gaslighting", "gaslighting",
                                            SAMPLE_TOPIC["hook"], SAMPLE_TOPIC["cta_line"])
        for tag in builder.BASE_TAGS:
            self.assertIn(tag, meta["tags"])
        self.assertIn("gaslighting", meta["tags"])


class ShortMetadataTests(unittest.TestCase):
    def test_title_includes_shorts_marker(self):
        meta = builder.build_short_metadata("Gaslighting", "gaslighting", SAMPLE_TOPIC["hook"], 0)
        self.assertIn("#shorts", meta["title"])

    def test_includes_index(self):
        meta = builder.build_short_metadata("Gaslighting", "gaslighting", SAMPLE_TOPIC["hook"], 1)
        self.assertEqual(meta["index"], 1)


class BundleTests(unittest.TestCase):
    def test_bundle_has_long_and_two_shorts(self):
        bundle = builder.build_metadata_bundle(SAMPLE_SCRIPTS_DOC, SAMPLE_TOPIC)
        self.assertEqual(bundle["long"]["kind"], "long")
        self.assertEqual(len(bundle["shorts"]), 2)

    def test_bundle_without_topic_falls_back_to_script_title(self):
        bundle = builder.build_metadata_bundle(SAMPLE_SCRIPTS_DOC, None)
        self.assertIn("Gaslighting", bundle["long"]["title"])

    def test_bundle_skips_non_dict_shorts(self):
        doc = dict(SAMPLE_SCRIPTS_DOC, shorts=[{"index": 0, "narration_text": "x"}, "garbage"])
        bundle = builder.build_metadata_bundle(doc, SAMPLE_TOPIC)
        self.assertEqual(len(bundle["shorts"]), 1)


class MainCliTests(unittest.TestCase):
    def test_end_to_end_writes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            scripts_file = tmp_path / "scripts.json"
            scripts_file.write_text(json.dumps(SAMPLE_SCRIPTS_DOC), encoding="utf-8")
            bank_file = tmp_path / "bank.json"
            bank_file.write_text(json.dumps({"topics": [SAMPLE_TOPIC]}), encoding="utf-8")
            out_file = tmp_path / "meta.json"
            rc = builder.main([
                "--scripts-file", str(scripts_file),
                "--topic-bank", str(bank_file),
                "--out", str(out_file),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(out_file.exists())
            written = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(written["topic_id"], "gaslighting")


if __name__ == "__main__":
    unittest.main()
