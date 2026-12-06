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

    def test_non_dict_asset_fails_closed(self):
        report = qg.evaluate_asset(42)  # type: ignore[arg-type]
        self.assertFalse(report["ok"])


if __name__ == "__main__":
    unittest.main()
