"""Tests for scripts/ch1_metadata_builder.py -- zero network, deterministic."""
from __future__ import annotations

import sys
import tempfile
import json
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import ch1_metadata_builder as builder, ch1_script_writer


SAMPLE_SCRIPTS_DOC = {
    "topic_id": "gaslighting",
    "topic_title": "Gaslighting",
    "long": {
        "kind": "long",
        "title": "Gaslighting",
        "hook": "The manipulation tactic that makes you question your own memory.",
        "narration_text": "...",
    },
    "shorts": [
        {"index": 0, "narration_text": "..."},
        {"index": 1, "narration_text": "..."},
    ],
}

SAMPLE_TOPIC = {
    "id": "gaslighting",
    "title": "Gaslighting",
    "hook": "The manipulation tactic that makes you question your own memory.",
    "core_concept": "Gaslighting is a pattern of manipulation where one person causes another to doubt their own perception, memory, or judgment.",
    "mechanism_points": [
        "Flat denial of things that demonstrably happened can erode trust in memory.",
        "Shifting blame back onto the target can redirect attention away from the original issue.",
    ],
    "real_world_cue": "A conversation that leaves you less sure of what happened is worth noticing.",
    "cta_line": "If this described someone in your life, that is worth sitting with.",
}


class LongMetadataTests(unittest.TestCase):
    def test_title_contains_topic_and_hook(self):
        meta = builder.build_long_metadata("Gaslighting", "gaslighting",
                                            SAMPLE_TOPIC["hook"], SAMPLE_TOPIC["cta_line"])
        self.assertIn("Gaslighting", meta["title"])

    def test_title_respects_max_length(self):
        long_hook = ("A specific behavior pattern can make people question their own memory. " * 10).strip()
        meta = builder.build_long_metadata("Gaslighting", "gaslighting", long_hook, "cta")
        self.assertLessEqual(len(meta["title"]), builder.MAX_TITLE_CHARS)

    def test_description_contains_cta(self):
        meta = builder.build_long_metadata("Gaslighting", "gaslighting",
                                            SAMPLE_TOPIC["hook"], SAMPLE_TOPIC["cta_line"])
        self.assertIn(SAMPLE_TOPIC["cta_line"], meta["description"])

    def test_tags_include_base_tags_and_topic(self):
        meta = builder.build_long_metadata(
            "Gaslighting",
            "gaslighting",
            SAMPLE_TOPIC["hook"],
            SAMPLE_TOPIC["cta_line"],
            search_context=" ".join(str(value) for value in SAMPLE_TOPIC.values()),
        )
        for tag in builder.BASE_TAGS:
            self.assertIn(tag, meta["tags"])
        self.assertIn("gaslighting", [tag.casefold() for tag in meta["tags"]])
        self.assertGreaterEqual(len(meta["seo_keywords"]), 20)
        self.assertLessEqual(len(meta["seo_keywords"]), 25)

    def test_description_starts_with_the_specific_topic_hook_and_rejects_generic_openers(self):
        meta = builder.build_long_metadata(
            "Gaslighting",
            "gaslighting",
            SAMPLE_TOPIC["hook"],
            SAMPLE_TOPIC["cta_line"],
        )
        self.assertEqual(meta["description"].splitlines()[0], SAMPLE_TOPIC["hook"])
        with self.assertRaisesRegex(ValueError, "strong, specific first line"):
            builder.build_long_metadata(
                "Gaslighting",
                "gaslighting",
                "In this video, we discuss manipulation.",
                SAMPLE_TOPIC["cta_line"],
            )


class ShortMetadataTests(unittest.TestCase):
    def test_title_includes_shorts_marker(self):
        meta = builder.build_short_metadata("Gaslighting", "gaslighting", SAMPLE_TOPIC["hook"], 0)
        self.assertIn("#shorts", meta["title"])

    def test_includes_index(self):
        meta = builder.build_short_metadata("Gaslighting", "gaslighting", SAMPLE_TOPIC["hook"], 1)
        self.assertEqual(meta["index"], 1)


class BundleTests(unittest.TestCase):
    def test_bundle_has_long_and_two_shorts_with_twenty_to_twenty_five_keywords(self):
        bundle = builder.build_metadata_bundle(SAMPLE_SCRIPTS_DOC, SAMPLE_TOPIC)
        self.assertEqual(bundle["long"]["kind"], "long")
        self.assertEqual(len(bundle["shorts"]), 2)
        self.assertEqual(bundle["long"]["description"].splitlines()[0], SAMPLE_TOPIC["hook"])
        self.assertTrue(all(short["description"].splitlines()[0] == SAMPLE_TOPIC["hook"] for short in bundle["shorts"]))
        self.assertGreaterEqual(len(bundle["seo_keywords"]), 20)
        self.assertLessEqual(len(bundle["seo_keywords"]), 25)
        self.assertEqual(bundle["seo_keywords"], bundle["shorts"][0]["seo_keywords"])
        self.assertTrue(bundle["long"]["caption_seo"]["review_required"])
        for item in [bundle["long"], *bundle["shorts"]]:
            self.assertTrue(20 <= len(item["seo_keywords"]) <= 25)
            tag_chars = sum(len(tag) for tag in item["tags"]) + max(0, len(item["tags"]) - 1)
            self.assertLessEqual(tag_chars, 500)

    def test_every_topic_emits_twenty_keywords_and_upload_safe_tags(self):
        root = Path(__file__).resolve().parents[1]
        topics = json.loads((root / "config" / "ch1-topic-bank.json").read_text(encoding="utf-8"))["topics"]
        for topic in topics:
            with self.subTest(topic=topic["id"]):
                scripts_doc = ch1_script_writer.build_scripts_for_topic(topic)
                bundle = builder.build_metadata_bundle(scripts_doc, topic)
                self.assertTrue(20 <= len(bundle["seo_keywords"]) <= 25)
                for item in [bundle["long"], *bundle["shorts"]]:
                    tag_chars = sum(len(tag) for tag in item["tags"]) + max(0, len(item["tags"]) - 1)
                    self.assertLessEqual(tag_chars, 500)
                    self.assertEqual(item["description"].splitlines()[0], topic["hook"])

    def test_bundle_without_topic_uses_script_hook_and_title(self):
        bundle = builder.build_metadata_bundle(SAMPLE_SCRIPTS_DOC, None)
        self.assertIn("Gaslighting", bundle["long"]["title"])
        self.assertEqual(bundle["long"]["description"].splitlines()[0], SAMPLE_SCRIPTS_DOC["long"]["hook"])

    def test_bundle_finds_topic_hook_after_channel_intro_in_narration(self):
        scripts_doc = dict(SAMPLE_SCRIPTS_DOC)
        scripts_doc["long"] = {
            "title": "Gaslighting",
            "narration_text": f"This is Unfortunately Human. {SAMPLE_TOPIC['hook']} {SAMPLE_TOPIC['core_concept']}",
        }
        bundle = builder.build_metadata_bundle(scripts_doc, None)
        self.assertEqual(bundle["long"]["description"].splitlines()[0], SAMPLE_TOPIC["hook"])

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
