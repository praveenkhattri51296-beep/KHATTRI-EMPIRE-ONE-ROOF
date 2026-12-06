import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import facebook_quality_gate as qg  # noqa: E402


class TestFacebookQualityGate(unittest.TestCase):
    def test_well_formed_crosspost_passes(self):
        asset = {
            "source_channel": "CH2",
            "source_rights_cleared": True,
            "source_qc_state": "pass",
            "captions_attached": True,
            "draft_placeholder": False,
            "page_post_text": "New Toonbaazi clip is here: EP01 premium native cut!",
            "page_post_hook": "Pehle 3 second me hi twist reveal hota hai.",
            "watermark_text": "TOONBAAZI",
            "premium_score": 100,
            "premium_graded": True,
        }
        report = qg.evaluate_asset(asset)
        self.assertTrue(report["ok"], report["failures"])

    def test_asset_without_premium_grade_is_rejected(self):
        asset = {
            "source_channel": "CH2",
            "source_rights_cleared": True,
            "source_qc_state": "pass",
            "captions_attached": True,
            "draft_placeholder": False,
            "page_post_text": "New Toonbaazi clip is here: EP01 premium native cut!",
            "page_post_hook": "Pehle 3 second me hi twist reveal hota hai.",
        }
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("premium_grade_gate" in f for f in report["failures"]))

    def test_disallowed_source_channel_is_rejected(self):
        asset = {
            "source_channel": "Instagram",
            "source_rights_cleared": True,
            "source_qc_state": "pass",
            "captions_attached": True,
        }
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("source_channel" in f for f in report["failures"]))

    def test_unrights_cleared_source_is_rejected(self):
        asset = {
            "source_channel": "CH2",
            "source_rights_cleared": False,
            "source_qc_state": "pass",
            "captions_attached": True,
        }
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("rights_cleared" in f for f in report["failures"]))

    def test_missing_captions_is_rejected(self):
        asset = {
            "source_channel": "CH2",
            "source_rights_cleared": True,
            "source_qc_state": "pass",
            "captions_attached": False,
        }
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("caption track" in f for f in report["failures"]))

    def test_fearbait_post_text_is_rejected(self):
        asset = {
            "source_channel": "CH2",
            "source_rights_cleared": True,
            "source_qc_state": "pass",
            "captions_attached": True,
            "page_post_text": "You have a disorder, watch this clip",
        }
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("fear/diagnosis-bait" in f for f in report["failures"]))

    def test_ai_disclosure_is_allowed_in_post_description_metadata_not_video_text(self):
        asset = {
            "source_channel": "CH2",
            "source_rights_cleared": True,
            "source_qc_state": "pass",
            "captions_attached": True,
            "draft_placeholder": False,
            "page_post_text": "A premium Toonbaazi cut. AI-generated animation disclosure is included in this post caption.",
            "description": "AI-generated animation disclosure: Toonbaazi uses generated imagery.",
            "metadata": {"ai_disclosure": "This asset contains AI-generated visuals."},
            "page_post_hook": "A dramatic reveal changes the entire plan.",
            "watermark_text": "TOONBAAZI",
            "premium_score": 100,
            "premium_graded": True,
        }
        report = qg.evaluate_asset(asset)
        self.assertTrue(report["ok"], report["failures"])
        self.assertFalse(report["visual_text_gate"]["raster_ocr_claimed"])
        self.assertFalse(report["publish_authorized"])

        asset["on_screen_text"] = "AI-GENERATED"
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("on_screen_ai_text" in failure for failure in report["failures"]))
        self.assertTrue(any("outside caption/description/metadata" in failure for failure in report["failures"]))

    def test_non_channel_watermarks_and_desi_motifs_fail_visual_gate(self):
        asset = {
            "source_channel": "CH2",
            "source_rights_cleared": True,
            "source_qc_state": "pass",
            "captions_attached": True,
            "draft_placeholder": False,
            "page_post_text": "A polished premium Toonbaazi cut with original animation and a clear hook.",
            "page_post_hook": "A dramatic reveal changes the entire plan.",
            "watermark_text": "OTHER STUDIO",
            "visual_elements": ["cinematic lighting", "rangoli"],
            "premium_graded": True,
        }
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("unapproved_visual_branding" in failure for failure in report["failures"]))
        self.assertTrue(any("prohibited_visual_element" in failure for failure in report["failures"]))

    def test_daily_does_not_trigger_visual_ai_text_gate(self):
        report = qg.evaluate_visible_text({
            "on_screen_text": "Our daily stories use cinematic lighting.",
            "watermark_text": "TOONBAAZI",
        })
        self.assertTrue(report["ok"], report["failures"])
        self.assertFalse(report["raster_ocr_claimed"])
        self.assertFalse(report["authorizes_publish"])

    def test_non_dict_asset_fails_closed(self):
        report = qg.evaluate_asset(42)  # type: ignore[arg-type]
        self.assertFalse(report["ok"])


if __name__ == "__main__":
    unittest.main()
