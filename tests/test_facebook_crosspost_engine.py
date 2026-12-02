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


def _write_verified_source(root: Path) -> None:
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "facebook-content-strategy.json").write_text(
        json.dumps({"source_channels": ["CH2"]}), encoding="utf-8"
    )
    contract_source = engine.ROOT / engine.SOURCE_RELEASE_CONTRACT_REL
    (root / engine.SOURCE_RELEASE_CONTRACT_REL).write_bytes(contract_source.read_bytes())
    episode = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
    episode.mkdir(parents=True, exist_ok=True)
    video_rel = "toonbaazi/production/episodes/tb-s01e01/final.mp4"
    captions_rel = "toonbaazi/production/episodes/tb-s01e01/final.srt"
    video_bytes = b"verified CH2 video bytes"
    captions_bytes = b"1\n00:00:00,000 --> 00:00:01,000\nHello\n"
    (root / video_rel).write_bytes(video_bytes)
    (root / captions_rel).write_bytes(captions_bytes)
    review_bytes = json.dumps({
        "episode": "tb-s01e01",
        "checks": {name: "pass" for name in sorted(engine.REQUIRED_REVIEW_CHECKS)},
    }, sort_keys=True).encode("utf-8")
    (episode / "review-status.json").write_bytes(review_bytes)
    release = {
        "schema": "CH2_FACEBOOK_SOURCE_RELEASE_V1",
        "source_channel": "CH2",
        "episode": "tb-s01e01",
        "release_state": "READY",
        "source_video_path": video_rel,
        "source_video_sha256": _sha(video_bytes),
        "captions_srt_path": captions_rel,
        "captions_srt_sha256": _sha(captions_bytes),
        "review_status_sha256": _sha(review_bytes),
        "facebook_post_text": "Toonbaazi ka naya episode — captions ke saath dekho.",
        "draft_placeholder": False,
    }
    (episode / "facebook-source-release.json").write_text(json.dumps(release), encoding="utf-8")


class TestFacebookCrosspostEngine(unittest.TestCase):
    def test_no_evidence_files_means_honestly_empty_eligible_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = engine.build_manifest(Path(tmp))
            self.assertEqual(result["eligible_count"], 0)
            self.assertEqual(result["eligible"], [])
            self.assertEqual(result["external_network_calls"], 0)

    def test_review_status_alone_never_clears_a_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_verified_source(root)
            (root / engine.CH2_SOURCE_RELEASE_REL).unlink()
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=({"state": "VERIFIED", "full_rights_cleared": True}, [])):
                self.assertEqual(engine.eligible_source_assets(root), [])

    def test_nonpass_review_check_blocks_even_with_a_source_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_verified_source(root)
            review_path = root / engine.CH2_REVIEW_STATUS_REL
            review = json.loads(review_path.read_text(encoding="utf-8"))
            review["checks"]["asset_rights"] = "pass_pending_external_review"
            review_path.write_text(json.dumps(review), encoding="utf-8")
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=({"state": "VERIFIED", "full_rights_cleared": True}, [])):
                self.assertEqual(engine.eligible_source_assets(root), [])

    def test_missing_required_review_check_blocks_even_with_rebound_receipt_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_verified_source(root)
            review_path = root / engine.CH2_REVIEW_STATUS_REL
            review = json.loads(review_path.read_text(encoding="utf-8"))
            review["checks"].pop(sorted(engine.REQUIRED_REVIEW_CHECKS)[0])
            review_path.write_text(json.dumps(review, sort_keys=True), encoding="utf-8")
            release_path = root / engine.CH2_SOURCE_RELEASE_REL
            release = json.loads(release_path.read_text(encoding="utf-8"))
            release["review_status_sha256"] = _sha(review_path.read_bytes())
            release_path.write_text(json.dumps(release), encoding="utf-8")
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=({"state": "VERIFIED", "full_rights_cleared": True}, [])):
                self.assertEqual(engine.eligible_source_assets(root), [])

    def test_contract_cannot_silently_reduce_required_review_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_verified_source(root)
            contract_path = root / engine.SOURCE_RELEASE_CONTRACT_REL
            contract = json.loads(contract_path.read_text(encoding="utf-8"))
            contract["required_review_checks"].pop()
            contract_path.write_text(json.dumps(contract), encoding="utf-8")
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=({"state": "VERIFIED", "full_rights_cleared": True}, [])):
                self.assertEqual(engine.eligible_source_assets(root), [])

    def test_source_release_cannot_claim_a_file_from_another_channel(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_verified_source(root)
            ch3_video = root / "ch3" / "production" / "unrelated.mp4"
            ch3_video.parent.mkdir(parents=True)
            ch3_video.write_bytes(b"not a CH2 source")
            release_path = root / engine.CH2_SOURCE_RELEASE_REL
            release = json.loads(release_path.read_text(encoding="utf-8"))
            release["source_video_path"] = "ch3/production/unrelated.mp4"
            release["source_video_sha256"] = _sha(ch3_video.read_bytes())
            release_path.write_text(json.dumps(release), encoding="utf-8")
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=({"state": "VERIFIED", "full_rights_cleared": True}, [])):
                self.assertEqual(engine.eligible_source_assets(root), [])

    def test_all_checks_receipt_hashes_and_exact_rights_gate_are_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_verified_source(root)
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=({"state": "PENDING", "full_rights_cleared": False}, [])):
                self.assertEqual(engine.build_manifest(root)["eligible_count"], 0)
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=({"state": "VERIFIED", "full_rights_cleared": True}, [])):
                manifest = engine.build_manifest(root)
            self.assertEqual(manifest["eligible_count"], 1)
            self.assertEqual(manifest["eligible"][0]["source_channel"], "CH2")
            self.assertEqual(manifest["eligible"][0]["source_qc_state"], "pass")

    def test_source_release_must_explicitly_mark_itself_nonplaceholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_verified_source(root)
            release_path = root / engine.CH2_SOURCE_RELEASE_REL
            release = json.loads(release_path.read_text(encoding="utf-8"))
            release.pop("draft_placeholder")
            release_path.write_text(json.dumps(release), encoding="utf-8")
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=({"state": "VERIFIED", "full_rights_cleared": True}, [])):
                self.assertEqual(engine.eligible_source_assets(root), [])

    def test_tampered_source_video_hash_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_verified_source(root)
            release_path = root / engine.CH2_SOURCE_RELEASE_REL
            release = json.loads(release_path.read_text(encoding="utf-8"))
            release["source_video_sha256"] = "0" * 64
            release_path.write_text(json.dumps(release), encoding="utf-8")
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=({"state": "VERIFIED", "full_rights_cleared": True}, [])):
                self.assertEqual(engine.eligible_source_assets(root), [])

    def test_path_traversal_in_release_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_verified_source(root)
            release_path = root / engine.CH2_SOURCE_RELEASE_REL
            release = json.loads(release_path.read_text(encoding="utf-8"))
            release["source_video_path"] = "../../outside.mp4"
            release_path.write_text(json.dumps(release), encoding="utf-8")
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=({"state": "VERIFIED", "full_rights_cleared": True}, [])):
                self.assertEqual(engine.eligible_source_assets(root), [])

    def test_symlinked_source_media_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside_tmp:
            root = Path(tmp)
            _write_verified_source(root)
            outside = Path(outside_tmp) / "private.mp4"
            outside.write_bytes(b"must not be used as CH2 media")
            source_path = root / "toonbaazi/production/episodes/tb-s01e01/final.mp4"
            source_path.unlink()
            try:
                source_path.symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is not available on this platform")
            release_path = root / engine.CH2_SOURCE_RELEASE_REL
            release = json.loads(release_path.read_text(encoding="utf-8"))
            release["source_video_sha256"] = _sha(outside.read_bytes())
            release_path.write_text(json.dumps(release), encoding="utf-8")
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=({"state": "VERIFIED", "full_rights_cleared": True}, [])):
                self.assertEqual(engine.eligible_source_assets(root), [])

    def test_facebook_allowlist_must_be_ch2_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_verified_source(root)
            config = root / engine.FACEBOOK_STRATEGY_REL
            config.write_text(json.dumps({"source_channels": ["CH2", "CH3"]}), encoding="utf-8")
            with patch.object(engine.rights_clearance_gate, "evaluate", return_value=({"state": "VERIFIED", "full_rights_cleared": True}, [])):
                self.assertEqual(engine.eligible_source_assets(root), [])

    def test_ch3_drafts_are_never_eligible_even_if_self_claimed_rights_cleared(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            drafts_dir = root / "ch3" / "production" / "drafts"
            drafts_dir.mkdir(parents=True)
            (drafts_dir / "CH3-DRAFT-001.json").write_text(json.dumps({
                "slot_id": "CH3-DRAFT-001", "rights_cleared": True,
            }))
            result = engine.build_manifest(root)
            self.assertEqual(result["eligible_count"], 0)

    def test_current_repo_state_has_nothing_eligible_yet(self):
        result = engine.build_manifest(engine.ROOT)
        self.assertEqual(result["eligible_count"], 0)


if __name__ == "__main__":
    unittest.main()
