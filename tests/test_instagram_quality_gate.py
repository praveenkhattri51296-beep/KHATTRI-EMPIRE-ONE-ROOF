import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import instagram_quality_gate as qg  # noqa: E402


class TestInstagramQualityGate(unittest.TestCase):
    def test_well_formed_disclosed_post_passes(self):
        asset = {
            "draft_placeholder": False,
            "caption": "Behind the scenes: this animated clip was made with AI tools. #Toonbaazi",
            "disclosed_as_ai": True,
            "shots": [{"on_screen": "A CLEANER CREATOR WORKFLOW", "caption": "Build a sharper story in less time."}],
        }
        report = qg.evaluate_asset(asset)
        self.assertTrue(report["ok"], report["failures"])

    def test_visual_ai_text_is_rejected_even_when_disclosure_is_in_caption(self):
        asset = {
            "draft_placeholder": False,
            "caption": "This AI-made scene is disclosed in the caption.",
            "disclosed_as_ai": True,
            "shots": [{"beat": "hook", "on_screen": "AI VISUAL STORY", "caption": "A cleaner creator story."}],
        }
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertIn("on_screen_ai_text:shots[0].on_screen", report["failures"])
        self.assertFalse(report["visual_text_gate"]["raster_ocr_claimed"])
        self.assertFalse(report["visual_text_gate"]["authorizes_publish"])

    def test_description_or_metadata_can_carry_disclosure(self):
        for surface, value in (
            ("description", "AI-generated visuals, clearly labeled in this post description."),
            ("metadata", {"production_note": "Animated visual story made with generated imagery."}),
        ):
            asset = {
                "draft_placeholder": False,
                "caption": "A clean studio workflow in three steps.",
                "disclosed_as_ai": True,
                "shots": [{"on_screen": "A CLEANER CREATOR WORKFLOW", "caption": "Build a sharper story."}],
                surface: value,
            }
            report = qg.evaluate_asset(asset)
            self.assertTrue(report["ok"], f"{surface}: {report['failures']}")

    def test_daily_word_is_not_mistaken_for_ai_disclosure(self):
        asset = {
            "draft_placeholder": False,
            "caption": "Our daily studio workflow is ready.",
            "disclosed_as_ai": True,
            "shots": [{"on_screen": "A CLEANER CREATOR WORKFLOW", "caption": "Build a sharper story."}],
        }
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("disclosure" in failure for failure in report["failures"]))

    def test_all_topic_bank_disclosures_stay_in_caption_and_not_rendered_text(self):
        root = Path(__file__).resolve().parents[1]
        document = json.loads((root / "config" / "instagram-topic-bank.json").read_text(encoding="utf-8"))
        topics = document.get("topics")
        self.assertIsInstance(topics, list)
        self.assertEqual(len(topics), 31)
        for topic in topics:
            with self.subTest(topic=topic.get("id")):
                self.assertRegex(topic.get("caption", ""), qg.AI_DISCLOSURE_RE)
                visual = qg.evaluate_visible_text(topic)
                self.assertTrue(visual["ok"], visual["failures"])
                self.assertFalse(visual["raster_ocr_claimed"])

    def test_non_channel_watermark_is_rejected(self):
        report = qg.evaluate_visible_text({
            "shots": [{"on_screen": "A CLEANER CREATOR STORY", "watermark_text": "OTHER BRAND"}],
        })
        self.assertFalse(report["ok"])
        self.assertIn("unapproved_visual_branding:shots[0].watermark_text", report["failures"])

    def test_missing_placeholder_state_is_rejected(self):
        asset = {
            "caption": "Behind the scenes: an AI animated clip.",
            "disclosed_as_ai": True,
        }
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("draft_placeholder" in failure for failure in report["failures"]))

    def test_undisclosed_post_is_rejected_even_if_flag_is_true(self):
        asset = {"caption": "New clip just dropped!", "disclosed_as_ai": True}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("disclosure" in f for f in report["failures"]))

    def test_flag_false_is_rejected_even_with_marker_in_caption(self):
        asset = {"caption": "This is an AI animated clip", "disclosed_as_ai": False}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("disclosure" in f for f in report["failures"]))

    def test_caption_over_length_limit_is_rejected(self):
        asset = {"caption": ("AI animated clip. " + "x" * 2300), "disclosed_as_ai": True}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("exceeds" in f for f in report["failures"]))

    def test_fearbait_caption_is_rejected(self):
        asset = {"caption": "You have a disorder, AI generated clip inside", "disclosed_as_ai": True}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("fear/diagnosis-bait" in f for f in report["failures"]))

    def test_cross_channel_asset_is_rejected_even_if_source_qc_passed(self):
        asset = {
            "draft_placeholder": False,
            "caption": "AI animated clip from Toonbaazi",
            "disclosed_as_ai": True,
            "source_channel": "CH2",
            "source_qc_state": "pass",
        }
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("original Instagram assets only" in failure for failure in report["failures"]))

    def test_non_dict_asset_fails_closed(self):
        report = qg.evaluate_asset([])  # type: ignore[arg-type]
        self.assertFalse(report["ok"])


if __name__ == "__main__":
    unittest.main()
