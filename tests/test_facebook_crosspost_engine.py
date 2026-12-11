import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import facebook_crosspost_engine as engine  # noqa: E402


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TestFacebookCrosspostEngine(unittest.TestCase):
    def _released_fixture(self, root: Path) -> dict:
        config_dir = root / "config"
        config_dir.mkdir(parents=True)
        contract = json.loads((engine.ROOT / engine.CONTRACT_REL).read_text(encoding="utf-8"))
        (root / engine.CONTRACT_REL).write_text(json.dumps(contract), encoding="utf-8")

        episode_dir = root / "toonbaazi/production/episodes/tb-s01e01"
        episode_dir.mkdir(parents=True)
        video_rel = "toonbaazi/production/episodes/tb-s01e01/final.mp4"
        captions_rel = "toonbaazi/production/episodes/tb-s01e01/final.srt"
        video_bytes = b"exact CH2 final video bytes"
        captions_bytes = b"1\n00:00:00,000 --> 00:00:01,000\nVerified caption\n"
        (root / video_rel).write_bytes(video_bytes)
        (root / captions_rel).write_bytes(captions_bytes)

        review = {
            "version": 1,
            "episode": engine.EPISODE,
            "checks": {name: "pass" for name in engine.EXPECTED_REVIEW_CHECKS},
            "release_ready": True,
        }
        review_raw = json.dumps(review, sort_keys=True).encode("utf-8")
        (root / engine.REVIEW_REL).write_bytes(review_raw)

        receipt = {
            "schema": "CH2_FACEBOOK_SOURCE_RELEASE_V1",
            "episode": engine.EPISODE,
            "source_channel": "CH2",
            "release_state": "READY",
            "source_video_path": video_rel,
            "source_video_sha256": _sha(video_bytes),
            "captions_srt_path": captions_rel,
            "captions_srt_sha256": _sha(captions_bytes),
            "review_status_sha256": _sha(review_raw),
            "rights_gate_state": "VERIFIED",
            "facebook_post_text": "Toonbaazi ka Facebook-native cut.",
            "draft_placeholder": False,
            # A released CH2 source states its scene variety; a receipt without
            # it cannot reach Facebook, because the variant's visual variety
            # would be uncheckable.
            "scene_image_sha256s": ["a" * 64, "b" * 64],
        }
        (root / engine.RECEIPT_REL).write_text(json.dumps(receipt), encoding="utf-8")
        return {"contract": contract, "review": review, "receipt": receipt}

    @staticmethod
    def _verified_rights():
        return ({
            "ok": True,
            "state": "VERIFIED",
            "full_rights_cleared": True,
            "publish_authorized": False,
            "items_verified": 6,
        }, [])

    def _eligible(self, root: Path) -> list[dict]:
        with patch.object(engine.rights_clearance_gate, "evaluate", return_value=self._verified_rights()):
            return engine.eligible_source_assets(root)

    def test_missing_source_receipt_means_empty_eligibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(engine.build_manifest(root)["eligible_count"], 0)

    def test_review_asset_rights_pass_alone_is_not_a_facebook_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            episode_dir = root / "toonbaazi/production/episodes/tb-s01e01"
            episode_dir.mkdir(parents=True)
            (episode_dir / "review-status.json").write_text(json.dumps({
                "version": 1,
                "episode": engine.EPISODE,
                "checks": {"asset_rights": "pass"},
            }), encoding="utf-8")
            self.assertEqual(engine.eligible_source_assets(root), [])

    def test_exact_ch2_release_is_consumed_with_hashes_and_separate_team_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._released_fixture(root)
            eligible = self._eligible(root)
        self.assertEqual(len(eligible), 1)
        row = eligible[0]
        self.assertEqual(row["source_channel"], "CH2")
        self.assertEqual(row["episode"], engine.EPISODE)
        self.assertEqual(row["source_release_path"], engine.RECEIPT_REL)
        self.assertEqual(row["source_video_sha256"], _sha(b"exact CH2 final video bytes"))
        self.assertEqual(row["captions_srt_sha256"], _sha(b"1\n00:00:00,000 --> 00:00:01,000\nVerified caption\n"))
        self.assertRegex(row["source_release_sha256"], r"^[a-f0-9]{64}$")
        self.assertTrue(row["rights_cleared"])
        self.assertEqual(row["source_qc_state"], "pass")

    def test_rights_gate_must_independently_return_verified_without_publish_authority(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._released_fixture(root)
            blocked = ({
                "ok": True,
                "state": "PENDING",
                "full_rights_cleared": False,
                "publish_authorized": False,
                "items_verified": 0,
            }, [])
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=blocked):
                self.assertEqual(engine.eligible_source_assets(root), [])
            unsafe = ({
                "ok": True,
                "state": "VERIFIED",
                "full_rights_cleared": True,
                "publish_authorized": True,
                "items_verified": 6,
            }, [])
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=unsafe):
                self.assertEqual(engine.eligible_source_assets(root), [])

    def test_review_hash_and_exact_pass_set_are_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = self._released_fixture(root)
            fixture["review"]["checks"][engine.EXPECTED_REVIEW_CHECKS[0]] = "pass_pending_review"
            review_raw = json.dumps(fixture["review"], sort_keys=True).encode("utf-8")
            (root / engine.REVIEW_REL).write_bytes(review_raw)
            fixture["receipt"]["review_status_sha256"] = _sha(review_raw)
            (root / engine.RECEIPT_REL).write_text(json.dumps(fixture["receipt"]), encoding="utf-8")
            self.assertEqual(self._eligible(root), [])

    def test_review_release_ready_must_be_true(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = self._released_fixture(root)
            fixture["review"]["release_ready"] = False
            review_raw = json.dumps(fixture["review"], sort_keys=True).encode("utf-8")
            (root / engine.REVIEW_REL).write_bytes(review_raw)
            fixture["receipt"]["review_status_sha256"] = _sha(review_raw)
            (root / engine.RECEIPT_REL).write_text(json.dumps(fixture["receipt"]), encoding="utf-8")
            self.assertEqual(self._eligible(root), [])

    def test_media_hash_mismatch_blocks_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._released_fixture(root)
            (root / "toonbaazi/production/episodes/tb-s01e01/final.mp4").write_bytes(b"changed source")
            self.assertEqual(self._eligible(root), [])

    def test_non_ch2_path_and_symlinked_media_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = self._released_fixture(root)
            fixture["receipt"]["source_video_path"] = "ch3/production/final.mp4"
            (root / engine.RECEIPT_REL).write_text(json.dumps(fixture["receipt"]), encoding="utf-8")
            self.assertEqual(self._eligible(root), [])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            self._released_fixture(root)
            outside = Path(tmp) / "outside.mp4"
            outside.write_bytes(b"external bytes")
            video = root / "toonbaazi/production/episodes/tb-s01e01/final.mp4"
            video.unlink()
            try:
                video.symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is not available on this platform")
            self.assertEqual(self._eligible(root), [])

    def test_symlinked_release_receipt_and_review_status_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            self._released_fixture(root)
            receipt = root / engine.RECEIPT_REL
            receipt_copy = root / "receipt-copy.json"
            receipt_copy.write_bytes(receipt.read_bytes())
            receipt.unlink()
            try:
                receipt.symlink_to(receipt_copy)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is not available on this platform")
            self.assertEqual(self._eligible(root), [])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            self._released_fixture(root)
            review = root / engine.REVIEW_REL
            review_copy = root / "review-copy.json"
            review_copy.write_bytes(review.read_bytes())
            review.unlink()
            try:
                review.symlink_to(review_copy)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is not available on this platform")
            self.assertEqual(self._eligible(root), [])

    def test_contract_cannot_merge_teams_or_weaken_the_receipt_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = self._released_fixture(root)
            fixture["contract"]["ownership_boundary"]["facebook_production_team_and_toolchain_separate_from_ch2"] = False
            (root / engine.CONTRACT_REL).write_text(json.dumps(fixture["contract"]), encoding="utf-8")
            contract, failures = engine.validate_source_release_contract(root)
            eligible = self._eligible(root)
        self.assertIsNone(contract)
        self.assertTrue(any("separate team/tool/queue" in failure for failure in failures))
        self.assertEqual(eligible, [])

    def test_ch3_drafts_are_never_facebook_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            drafts_dir = root / "ch3/production/drafts"
            drafts_dir.mkdir(parents=True)
            (drafts_dir / "CH3-DRAFT-001.json").write_text(json.dumps({
                "source_channel": "CH3",
                "source_rights_cleared": True,
            }), encoding="utf-8")
            self.assertEqual(engine.build_manifest(root)["eligible"], [])

    def test_current_repo_state_has_no_separately_released_asset_yet(self):
        report = engine.build_manifest(engine.ROOT)
        self.assertEqual(report["eligible_count"], 0)
        self.assertEqual(report["team_boundary"], "FACEBOOK_TEAM_AND_TOOLCHAIN_SEPARATE_CH2_HASH_BOUND_RELEASE_ONLY")
        self.assertFalse(report["publish_authorized"])
        self.assertFalse(report["publishing_performed"])


if __name__ == "__main__":
    unittest.main()
