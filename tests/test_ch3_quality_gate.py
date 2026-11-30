import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ch3_quality_gate as qg  # noqa: E402

LOCKED_VOICES = {
    "cast": {
        "ROCKY": {"identity_state": "OWNER_CONFIRMED_LOCKED"},
        "KHATTRI": {"identity_state": "OWNER_CONFIRMED_LOCKED"},
        "GOLU": {"identity_state": "NO_USABLE_SAMPLE_IN_DRIVE"},
    }
}


class TestCh3QualityGate(unittest.TestCase):
    def test_well_formed_draft_with_locked_voices_passes(self):
        asset = {
            "hook": "You will not believe what happened at Chai Circuit",
            "logline": "A privacy mixup forces three friends to choose honesty.",
            "shots": [{}] * 9,
            "voice_roles": ["ROCKY", "KHATTRI"],
            "rights_cleared": True,
        }
        report = qg.evaluate_asset(asset, LOCKED_VOICES)
        self.assertTrue(report["ok"], report["failures"])

    def test_missing_hook_is_rejected(self):
        asset = {"shots": [{}] * 9, "voice_roles": ["ROCKY"], "rights_cleared": True}
        report = qg.evaluate_asset(asset, LOCKED_VOICES)
        self.assertFalse(report["ok"])
        self.assertTrue(any("hook" in f for f in report["failures"]))

    def test_fearbait_term_in_hook_is_rejected(self):
        asset = {
            "hook": "You have a disorder nobody talks about",
            "shots": [{}] * 9,
            "voice_roles": ["ROCKY"],
            "rights_cleared": True,
        }
        report = qg.evaluate_asset(asset, LOCKED_VOICES)
        self.assertFalse(report["ok"])
        self.assertTrue(any("fear/diagnosis-bait" in f for f in report["failures"]))

    def test_shot_count_out_of_range_is_rejected(self):
        asset = {
            "hook": "You won't guess this twist",
            "shots": [{}, {}],
            "voice_roles": ["ROCKY"],
            "rights_cleared": True,
        }
        report = qg.evaluate_asset(asset, LOCKED_VOICES)
        self.assertFalse(report["ok"])
        self.assertTrue(any("shot count" in f for f in report["failures"]))

    def test_unlocked_voice_role_is_rejected(self):
        asset = {
            "hook": "You will see Golu's new plan",
            "shots": [{}] * 9,
            "voice_roles": ["GOLU"],
            "rights_cleared": True,
        }
        report = qg.evaluate_asset(asset, LOCKED_VOICES)
        self.assertFalse(report["ok"])
        self.assertTrue(any("GOLU" in f for f in report["failures"]))

    def test_unrights_cleared_asset_is_rejected(self):
        asset = {
            "hook": "You need to see this",
            "shots": [{}] * 9,
            "voice_roles": ["ROCKY"],
            "rights_cleared": False,
        }
        report = qg.evaluate_asset(asset, LOCKED_VOICES)
        self.assertFalse(report["ok"])
        self.assertTrue(any("rights_cleared" in f for f in report["failures"]))

    def test_non_dict_asset_fails_closed(self):
        report = qg.evaluate_asset(None)  # type: ignore[arg-type]
        self.assertFalse(report["ok"])


if __name__ == "__main__":
    unittest.main()
