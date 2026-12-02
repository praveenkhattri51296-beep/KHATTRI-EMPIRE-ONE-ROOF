import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ch3_quality_gate as qg  # noqa: E402

VOICE_IDENTITY = {
    "host_name": "CH3 RESEARCH DESK",
    "voice_id": "voice-09",
    "identity_state": "SYSTEM_SELECTED",
}


def _good_asset(**overrides):
    asset = {
        "hook": "You will not believe what happened to this trend overnight",
        "logline": "An AI-researched breakdown of a real trending topic.",
        "shots": [{}] * 9,
        "voice_roles": ["CH3 RESEARCH DESK"],
        "rights_cleared": True,
        "disclosed_as_ai": True,
    }
    asset.update(overrides)
    return asset


class TestCh3QualityGate(unittest.TestCase):
    def test_well_formed_draft_with_own_voice_identity_passes(self):
        report = qg.evaluate_asset(_good_asset(), VOICE_IDENTITY)
        self.assertTrue(report["ok"], report["failures"])

    def test_missing_hook_is_rejected(self):
        asset = _good_asset()
        del asset["hook"]
        report = qg.evaluate_asset(asset, VOICE_IDENTITY)
        self.assertFalse(report["ok"])
        self.assertTrue(any("hook" in f for f in report["failures"]))

    def test_fearbait_term_in_hook_is_rejected(self):
        asset = _good_asset(hook="You have a disorder nobody talks about")
        report = qg.evaluate_asset(asset, VOICE_IDENTITY)
        self.assertFalse(report["ok"])
        self.assertTrue(any("fear/diagnosis-bait" in f for f in report["failures"]))

    def test_shot_count_out_of_range_is_rejected(self):
        asset = _good_asset(shots=[{}, {}])
        report = qg.evaluate_asset(asset, VOICE_IDENTITY)
        self.assertFalse(report["ok"])
        self.assertTrue(any("shot count" in f for f in report["failures"]))

    def test_voice_role_not_matching_ch3s_own_identity_is_rejected(self):
        asset = _good_asset(voice_roles=["ROCKY"])
        report = qg.evaluate_asset(asset, VOICE_IDENTITY)
        self.assertFalse(report["ok"])
        self.assertTrue(any("ROCKY" in f for f in report["failures"]))

    def test_voice_identity_not_a_real_selection_is_rejected(self):
        asset = _good_asset()
        pending_identity = {**VOICE_IDENTITY, "identity_state": "PENDING"}
        report = qg.evaluate_asset(asset, pending_identity)
        self.assertFalse(report["ok"])
        self.assertTrue(any("not a real selection" in f for f in report["failures"]))

    def test_owner_confirmed_locked_voice_identity_also_passes(self):
        asset = _good_asset()
        locked_identity = {**VOICE_IDENTITY, "identity_state": "OWNER_CONFIRMED_LOCKED"}
        report = qg.evaluate_asset(asset, locked_identity)
        self.assertTrue(report["ok"], report["failures"])

    def test_missing_ai_disclosure_is_rejected(self):
        asset = _good_asset(disclosed_as_ai=False, logline="A regular trending topic breakdown.")
        report = qg.evaluate_asset(asset, VOICE_IDENTITY)
        self.assertFalse(report["ok"])
        self.assertTrue(any("disclosure" in f for f in report["failures"]))

    def test_unrights_cleared_asset_is_rejected(self):
        asset = _good_asset(rights_cleared=False)
        report = qg.evaluate_asset(asset, VOICE_IDENTITY)
        self.assertFalse(report["ok"])
        self.assertTrue(any("rights_cleared" in f for f in report["failures"]))

    def test_non_dict_asset_fails_closed(self):
        report = qg.evaluate_asset(None)  # type: ignore[arg-type]
        self.assertFalse(report["ok"])


if __name__ == "__main__":
    unittest.main()
