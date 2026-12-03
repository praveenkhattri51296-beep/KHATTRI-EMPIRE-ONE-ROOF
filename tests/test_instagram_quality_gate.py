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
        }
        report = qg.evaluate_asset(asset)
        self.assertTrue(report["ok"], report["failures"])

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
