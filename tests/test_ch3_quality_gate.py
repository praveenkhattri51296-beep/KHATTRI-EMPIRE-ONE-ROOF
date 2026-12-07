import hashlib
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ch3_quality_gate as qg  # noqa: E402

VOICE_IDENTITY = {
    "host_name": "CH3 RESEARCH DESK",
    "voice_id": "kokoro_onnx:am_michael",
    "identity_state": "OWNER_CONFIRMED_LOCKED",
}


def _good_asset(**overrides):
    snapshot = "Fresh synthetic source snapshot used only by the quality-gate test fixture."
    asset = {
        "draft_placeholder": False,
        "source_evidence": {
            "schema": "CH3_SOURCE_EVIDENCE_V1",
            "sources": [{
                "source_id": "SRC-TEST-001",
                "title": "Synthetic test source",
                "url": "https://example.test/source",
                "captured_at_utc": datetime.now(timezone.utc).isoformat(),
                "snapshot_text": snapshot,
                "content_sha256": hashlib.sha256(snapshot.encode("utf-8")).hexdigest(),
            }],
            "claims": [{
                "claim_id": "CLAIM-TEST-001",
                "text": "A synthetic claim for source coverage testing.",
                "source_ids": ["SRC-TEST-001"],
            }],
        },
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

    def test_cross_channel_assets_are_rejected(self):
        report = qg.evaluate_asset(_good_asset(source_channel="CH2"), VOICE_IDENTITY)
        self.assertFalse(report["ok"])
        self.assertTrue(any("cross-channel" in failure for failure in report["failures"]))

    def test_structural_placeholder_is_rejected(self):
        report = qg.evaluate_asset(_good_asset(draft_placeholder=True), VOICE_IDENTITY)
        self.assertFalse(report["ok"])
        self.assertTrue(any("draft_placeholder" in failure for failure in report["failures"]))

    def test_missing_placeholder_state_is_rejected(self):
        asset = _good_asset()
        del asset["draft_placeholder"]
        report = qg.evaluate_asset(asset, VOICE_IDENTITY)
        self.assertFalse(report["ok"])
        self.assertTrue(any("draft_placeholder" in failure for failure in report["failures"]))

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

    def test_missing_voice_identity_fails_closed(self):
        report = qg.evaluate_asset(_good_asset(), voice_identity=None)
        self.assertFalse(report["ok"])
        self.assertTrue(any("voice identity is missing" in failure for failure in report["failures"]))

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

    def test_self_claimed_rights_flag_does_not_replace_own_ledger(self):
        report = qg.evaluate_asset(_good_asset(), VOICE_IDENTITY, rights_ledger={})
        self.assertFalse(report["ok"])
        self.assertTrue(any("own exact-source rights ledger" in failure for failure in report["failures"]))

    def test_uncleared_ledger_source_blocks_even_when_draft_claims_rights(self):
        ledger = {
            "schema": "CH3_ASSET_RIGHTS_LEDGER_V1",
            "channel": "CH3",
            "all_sources_cleared": True,
            "sources": [{
                "asset_type": "voice",
                "source": "synthetic test source",
                "rights_basis": "test fixture",
                "cleared": False,
            }],
        }
        report = qg.evaluate_asset(_good_asset(), VOICE_IDENTITY, rights_ledger=ledger)
        self.assertFalse(report["ok"])
        self.assertTrue(any("own exact-source rights ledger" in failure for failure in report["failures"]))

    def test_non_dict_asset_fails_closed(self):
        report = qg.evaluate_asset(None)  # type: ignore[arg-type]
        self.assertFalse(report["ok"])


if __name__ == "__main__":
    unittest.main()
