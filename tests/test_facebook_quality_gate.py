import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import facebook_quality_gate as qg  # noqa: E402


VALID_ASSET = {
    "source_channel": "CH2",
    "source_rights_cleared": True,
    "source_qc_state": "pass",
    "source_video_path": "toonbaazi/source.mp4",
    "source_video_sha256": "a" * 64,
    "rendered_video_path": "facebook/variant.mp4",
    "rendered_video_sha256": "b" * 64,
    "captions_srt_path": "toonbaazi/source.srt",
    "captions_srt_sha256": "c" * 64,
    "presentation_profile": "FACEBOOK_NATIVE_CUT_V1",
    "presentation_differs_from_source": True,
    "edits_applied": [
        "vertical_safe_reframe",
        "burned_in_native_captions",
        "facebook_branding_overlay",
    ],
    "captions_attached": True,
    "draft_placeholder": False,
    "page_post_text": "Toonbaazi ka naya episode — captions ke saath dekho.",
}


class TestFacebookQualityGate(unittest.TestCase):
    def test_native_facebook_variant_passes(self):
        report = qg.evaluate_asset(dict(VALID_ASSET))
        self.assertTrue(report["ok"], report["failures"])

    def test_disallowed_source_channel_is_rejected(self):
        asset = {**VALID_ASSET, "source_channel": "Instagram"}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("source_channel" in failure for failure in report["failures"]))

    def test_unrights_cleared_source_is_rejected(self):
        asset = {**VALID_ASSET, "source_rights_cleared": False}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("rights_cleared" in failure for failure in report["failures"]))

    def test_missing_captions_is_rejected(self):
        asset = {**VALID_ASSET, "captions_attached": False}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("caption track" in failure for failure in report["failures"]))

    def test_placeholder_draft_is_rejected(self):
        asset = {**VALID_ASSET, "draft_placeholder": True}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("draft_placeholder" in failure for failure in report["failures"]))

    def test_missing_placeholder_state_is_rejected(self):
        asset = {key: value for key, value in VALID_ASSET.items() if key != "draft_placeholder"}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("draft_placeholder" in failure for failure in report["failures"]))

    def test_malformed_edit_entries_fail_closed_without_crashing(self):
        asset = {**VALID_ASSET, "edits_applied": [{"unexpected": "object"}]}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("native edit" in failure for failure in report["failures"]))

    def test_missing_distinct_presentation_edits_is_rejected(self):
        asset = {**VALID_ASSET, "edits_applied": ["burned_in_native_captions"]}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("native edit" in failure for failure in report["failures"]))

    def test_byte_identical_source_copy_is_rejected(self):
        asset = {**VALID_ASSET, "rendered_video_sha256": VALID_ASSET["source_video_sha256"]}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("byte-identical" in failure for failure in report["failures"]))

    def test_invalid_hash_or_missing_path_is_rejected(self):
        asset = {**VALID_ASSET, "source_video_sha256": "not-a-hash", "rendered_video_path": ""}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("source_video_sha256" in failure for failure in report["failures"]))
        self.assertTrue(any("rendered_video_path" in failure for failure in report["failures"]))

    def test_fearbait_post_text_is_rejected(self):
        asset = {**VALID_ASSET, "page_post_text": "You have a disorder, watch this clip"}
        report = qg.evaluate_asset(asset)
        self.assertFalse(report["ok"])
        self.assertTrue(any("fear/diagnosis-bait" in failure for failure in report["failures"]))

    def test_non_dict_asset_fails_closed(self):
        report = qg.evaluate_asset(42)  # type: ignore[arg-type]
        self.assertFalse(report["ok"])


if __name__ == "__main__":
    unittest.main()
