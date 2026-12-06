import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import ch2_metadata_builder as builder  # noqa: E402


class TestCh2MetadataBuilderCaptionSeo(unittest.TestCase):
    def test_youtube_description_and_tags_use_the_channel_bound_seo_package(self):
        metadata = builder.build_metadata({
            "episode": "tb-s01e01",
            "title": "The Lost ID Card",
            "logline": "A Hinglish animated comedy-mystery about a missing campus ID.",
            "hook": "What happens when one missing ID card causes a campus-wide mix-up?",
            "cta_line": "Which clue did you spot first? Tell us below.",
        })
        package = metadata["caption_seo"]
        self.assertEqual(package["channel_id"], "CH2")
        self.assertEqual(package["source_channel"], "CH2")
        self.assertEqual(metadata["description"], package["caption"])
        self.assertIn("Toonbaazi", metadata["title"])
        self.assertIn("Toonbaazi", metadata["tags"])
        self.assertTrue(package["search_terms"])
        self.assertFalse(package["viral_outcome_guaranteed"])
        self.assertFalse(metadata["title_policy_violations"])

    def test_live_ch2_selection_uses_the_hash_verified_story_for_metadata(self):
        selection_path = (
            Path(__file__).resolve().parents[1]
            / "toonbaazi/production/episodes/tb-s01e01/active-selection.json"
        )
        selection = json.loads(selection_path.read_text(encoding="utf-8"))
        metadata = builder.build_metadata(selection)
        package = metadata["caption_seo"]

        self.assertEqual(metadata["title"], "Toonbaazi: Pyaar, Wi-Fi aur Dhokha")
        self.assertEqual(metadata["source_script_state"], "HASH_VERIFIED")
        self.assertEqual(metadata["source_script_path"], selection["active_script"])
        self.assertEqual(metadata["source_script_sha256"], selection["active_script_sha256"])
        self.assertIn("GOLU", package["hook"])
        self.assertIn("Wi-Fi", package["search_terms"])
        self.assertIn("Dhokha", package["search_terms"])
        self.assertIn("monsoon", package["search_terms"])
        self.assertNotIn("aur", package["search_terms"])
        self.assertNotIn("tb-s01e01", metadata["title"])

    def test_selected_script_hash_mismatch_fails_closed(self):
        selection_path = (
            Path(__file__).resolve().parents[1]
            / "toonbaazi/production/episodes/tb-s01e01/active-selection.json"
        )
        selection = json.loads(selection_path.read_text(encoding="utf-8"))
        selection["active_script_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "does not match"):
            builder.build_metadata(selection)

    def test_ch2_metadata_does_not_accept_another_channel_source(self):
        with self.assertRaisesRegex(ValueError, "source_channel"):
            # The builder owns the source binding; a package attempt from a
            # different source must not be blended into CH2 metadata.
            builder.build_metadata({
                "episode": "tb-s01e01",
                "title": "Test",
                "source_channel": "CH3",
            })


if __name__ == "__main__":
    unittest.main()
