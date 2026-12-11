"""Premium grade gate: deterministic 100/100 or fail-closed, honest scores."""
import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "deployment/tests"))

from scripts import empire_premium_grade_gate as pg  # noqa: E402


def _valid_ch3_source_evidence():
    snapshot = "Fresh synthetic source snapshot used only to test premium-gate wiring."
    return {
        "schema": "CH3_SOURCE_EVIDENCE_V1",
        "sources": [{
            "source_id": "SRC-PREMIUM-001",
            "title": "Synthetic premium-gate fixture",
            "url": "https://example.test/research",
            "captured_at_utc": datetime.now(timezone.utc).isoformat(),
            "snapshot_text": snapshot,
            "content_sha256": hashlib.sha256(snapshot.encode("utf-8")).hexdigest(),
        }],
        "claims": [{
            "claim_id": "CLAIM-PREMIUM-001",
            "text": "A synthetic test claim with explicit source coverage.",
            "source_ids": ["SRC-PREMIUM-001"],
        }],
    }


class PremiumGradeGateTests(unittest.TestCase):
    def test_unknown_channel_refuses(self):
        r = pg.evaluate("XYZ")
        self.assertFalse(r["ok"])
        self.assertEqual(r["score"], 0)

    def test_no_evidence_scores_zero_honestly(self):
        r = pg.evaluate("CH1")
        self.assertEqual(r["score"], 0)
        self.assertEqual(r["verdict"], "NOT_PREMIUM_0")

    def test_criteria_weights_sum_to_100_all_channels(self):
        for ch, rows in pg._criteria().items():
            self.assertEqual(sum(r["weight"] for r in rows), 100, ch)

    def test_facebook_ai_disclosure_counts_only_in_allowed_copy_metadata(self):
        self.assertTrue(pg._check_disclosure(
            {"description": "This video includes AI-generated visual elements."}, {}, "Facebook"
        ))
        self.assertTrue(pg._check_disclosure(
            {"metadata": {"disclosure": "AI-generated imagery is present."}}, {}, "Facebook"
        ))
        self.assertFalse(pg._check_disclosure(
            {"watermark_text": "AI-generated"}, {}, "Facebook"
        ))
        self.assertFalse(pg._check_disclosure(
            {"on_screen_text": "AI-generated"}, {}, "Facebook"
        ))
        self.assertFalse(pg._check_disclosure(
            {"description": "Daily stories for creators."}, {}, "Facebook"
        ))

    def test_ch2_premium_weights_are_unchanged(self):
        weights = {row["name"]: row["weight"] for row in pg._criteria()["CH2"]}
        self.assertEqual(weights, {
            "technical_render_qc": 30,
            "episode_cues_present": 25,
            "voice_cast_locked": 20,
            "rights_and_originality_clean": 15,
            "packaging_promise_complete": 10,
        })

    def test_ch2_exact_100_requires_complete_canonical_breakdown(self):
        with mock.patch.object(pg, "_evaluate_criterion", return_value=True):
            report = pg.evaluate("CH2")
        self.assertTrue(pg.is_ch2_premium_100(report))

        for field, value in (
            ("schema", "OTHER"),
            ("channel", "CH3"),
            ("ok", 1),
            ("score", 100.0),
            ("verdict", "NOT_PREMIUM_100"),
            ("breakdown", []),
        ):
            with self.subTest(field=field):
                self.assertFalse(pg.is_ch2_premium_100({**report, field: value}))

        incomplete = [dict(row) for row in report["breakdown"]]
        incomplete[0]["earned"] = 0
        self.assertFalse(pg.is_ch2_premium_100({**report, "breakdown": incomplete}))

    def test_ch2_technical_qc_requires_well_formed_empty_failures(self):
        from scripts import ch2_render_technical_qc

        with tempfile.TemporaryDirectory() as td:
            video = Path(td) / "candidate.mp4"
            video.write_bytes(b"candidate")
            for malformed in (
                {"ok": True},
                {"ok": True, "failures": ["hidden failure"]},
                {"ok": True, "failures": None},
            ):
                with self.subTest(report=malformed):
                    with mock.patch.object(
                        ch2_render_technical_qc,
                        "evaluate_channel_media_qc",
                        return_value=malformed,
                    ):
                        self.assertFalse(pg._check_technical_render_qc(video))

    def test_ch2_episode_cues_require_hash_bound_locked_non_rehearsal_audio(self):
        episode = {"episode": "tb-s01e01"}
        with tempfile.TemporaryDirectory() as td:
            episode_dir = Path(td) / "tb-s01e01"
            voice_dir = episode_dir / "voice-cues"
            voice_dir.mkdir(parents=True)
            cue_rows = []
            source_rows = []
            for i in range(47):
                cue_id = f"CUE-{i:03d}"
                speaker = ("GOLU", "KHATTRI", "ROCKY", "PROFESSOR")[i % 4]
                cue_rows.append({"id": cue_id, "speaker": speaker, "dialogue": f"line {i}"})
                source_path = voice_dir / f"{cue_id}.wav"
                source_path.write_bytes(bytes([i % 256]) * 2048)
                source_rows.append({
                    "cue_id": cue_id,
                    "speaker": speaker,
                    "source": "voice_cue_locked",
                    "rehearsal_tts": False,
                    "source_path": f"voice-cues/{cue_id}.wav",
                    "source_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
                })
            cues_path = episode_dir / "active-dialogue-cues.json"
            cues_path.write_text(
                json.dumps({"cue_count": 47, "cues": cue_rows}), encoding="utf-8"
            )
            video = Path(td) / "candidate.mp4"
            video.write_bytes(b"final candidate bytes" * 256)
            receipt = {
                "schema": "CH2_VIDEO_RENDER_RESULT_V3",
                "ok": True,
                "episode": "tb-s01e01",
                "output": str(video),
                "output_sha256": hashlib.sha256(video.read_bytes()).hexdigest(),
                "dialogue_cues_sha256": hashlib.sha256(cues_path.read_bytes()).hexdigest(),
                "dialogue_cue_count": 47,
                "dialogue_cue_sources": source_rows,
                "rehearsal_tts_used": False,
            }
            from scripts import voice_audition_registry_gate

            roles = ["GOLU", "KHATTRI", "ROCKY", "PROFESSOR"]
            verified_voice_report = {
                "ok": True,
                "state": "AUDITIONS_VERIFIED",
                "takes_verified": 4,
                "verified_exact_take_roles": roles,
                "roles": {role: "OWNER_CONFIRMED_LOCKED" for role in roles},
            }
            voice_evidence = {"locked_voices": roles, "expected_voice_roles": roles}
            with (
                mock.patch.object(pg, "CH2_EPISODE_DIR", episode_dir),
                mock.patch.object(voice_audition_registry_gate, "evaluate", return_value=(verified_voice_report, [])),
            ):
                self.assertTrue(pg._check_episode_cues(
                    episode, {**voice_evidence, "render_result": receipt, "cues_count": 0}, video
                ))
                # Caller-supplied summaries cannot rescue a missing or invalid receipt.
                self.assertFalse(pg._check_episode_cues(
                    episode,
                    {**voice_evidence,
                     "cues_count": 47, "expected_cues_count": 47,
                     "voice_sources": ["voice_cue_locked"] * 47,
                     "rehearsal_tts_used": False},
                    video,
                ))
                for change in (
                    {"rehearsal_tts_used": True},
                    {"output_sha256": "0" * 64},
                    {"dialogue_cues_sha256": "0" * 64},
                    {"dialogue_cue_count": 46},
                ):
                    with self.subTest(change=change):
                        self.assertFalse(pg._check_episode_cues(
                            episode, {**voice_evidence, "render_result": {**receipt, **change}}, video
                        ))

    def test_ch2_voice_cast_requires_complete_owner_selected_exact_takes(self):
        from scripts import voice_audition_registry_gate

        pending, failures = voice_audition_registry_gate.evaluate()
        self.assertFalse(failures)
        self.assertEqual(pending["state"], "FULL_CAST_IDENTITY_LOCK_AUDITIONS_PENDING")
        self.assertEqual(pending["takes_verified"], 0)
        self.assertEqual(pending["verified_exact_take_roles"], [])
        roles = sorted(pending["roles"])
        episode = {"episode": "tb-s01e01"}
        evidence = {"locked_voices": roles, "expected_voice_roles": roles}
        # Owner-locked identities do not stand in for verified exact takes.
        self.assertFalse(pg._check_voice_cast_locked(episode, evidence))

        verified = {
            "ok": True,
            "state": "AUDITIONS_VERIFIED",
            "takes_verified": len(roles),
            "verified_exact_take_roles": roles,
            "roles": pending["roles"],
        }
        with mock.patch.object(voice_audition_registry_gate, "evaluate", return_value=(verified, [])):
            self.assertTrue(pg._check_voice_cast_locked(episode, evidence))
            self.assertFalse(pg._check_voice_cast_locked(episode, {
                "locked_voices": roles[:-1], "expected_voice_roles": roles,
            }))
            self.assertFalse(pg._check_voice_cast_locked(episode, {
                "locked_voices": roles, "expected_voice_roles": roles[:-1],
            }))

    def test_ch2_caller_boolean_cannot_bypass_rights_or_originality_receipts(self):
        from scripts import originality_review_gate, rights_clearance_gate

        pending_rights = ({"state": "PENDING", "full_rights_cleared": False, "publish_authorized": False}, [])
        pending_originality = ({"state": "PENDING_INDEPENDENT_REVIEW", "independent_originality_passed": False, "publish_authorized": False}, [])
        with (
            mock.patch.object(rights_clearance_gate, "evaluate", return_value=pending_rights),
            mock.patch.object(originality_review_gate, "evaluate", return_value=pending_originality),
        ):
            self.assertFalse(pg._check_rights_originality(
                {"episode": "tb-s01e01"}, {"originality_clean": True}
            ))

    def test_ch3_premium_citations_use_existing_fact_check_and_keep_weight(self):
        report = pg.evaluate("CH3", draft={"source_evidence": _valid_ch3_source_evidence()})
        citation = next(row for row in report["breakdown"] if row["criterion"] == "source_citations_present")
        self.assertEqual(citation["weight"], 20)
        self.assertTrue(citation["passed"], citation)
        self.assertEqual(citation["earned"], 20)
        # All other CH3 requirements remain active; citation evidence alone is
        # not a synthetic overall premium pass.
        self.assertFalse(report["ok"])
        self.assertLess(report["score"], 100)

    def test_ch3_premium_citations_reject_bare_sources_list(self):
        report = pg.evaluate("CH3", draft={"sources": [{"url": "https://example.test/"}]})
        citation = next(row for row in report["breakdown"] if row["criterion"] == "source_citations_present")
        self.assertFalse(citation["passed"])
        self.assertFalse(report["ok"])

    def test_ch3_premium_citations_reject_tampered_source_snapshot(self):
        evidence = _valid_ch3_source_evidence()
        evidence["sources"][0]["content_sha256"] = "0" * 64
        report = pg.evaluate("CH3", draft={"source_evidence": evidence})
        citation = next(row for row in report["breakdown"] if row["criterion"] == "source_citations_present")
        self.assertFalse(citation["passed"])
        self.assertFalse(report["ok"])

    def test_ch3_premium_citations_require_claim_source_mapping(self):
        evidence = _valid_ch3_source_evidence()
        evidence["claims"][0]["source_ids"] = []
        report = pg.evaluate("CH3", draft={"source_evidence": evidence})
        citation = next(row for row in report["breakdown"] if row["criterion"] == "source_citations_present")
        self.assertFalse(citation["passed"])
        self.assertFalse(report["ok"])

    def test_ch3_premium_citations_accept_full_evidence_from_extra_json(self):
        report = pg.evaluate("CH3", draft={}, extra={"source_evidence": _valid_ch3_source_evidence()})
        citation = next(row for row in report["breakdown"] if row["criterion"] == "source_citations_present")
        self.assertTrue(citation["passed"], citation)
        self.assertEqual(citation["weight"], 20)
        self.assertFalse(report["ok"])

    def test_ch3_draft_from_live_feed_scores_100_end_to_end(self):
        """The real CH3 producer and the premium gate must agree.

        Regression: this gate graded CH3's base quality criterion by calling
        ``ch3_quality_gate.evaluate_asset(draft)`` with no voice identity, so
        the criterion always failed with "voice identity is missing or invalid"
        even though config/ch3-voice-identity.json is valid and the CLI loads
        it. Every CH3 run therefore capped at 55/100 and the workflow skipped
        rendering while still reporting success.
        """
        from scripts import ch3_live_feed as lf

        item = {
            "title": "Researchers map ancient groundwater beneath the Sahara",
            "url": "https://example.test/ancient-water",
            "source_name": "Example Research Desk",
            "summary": (
                "A survey team mapped deep groundwater across the eastern Sahara. "
                "The dataset came from satellite radar and field sampling. "
                "Analysts say the finding changes how recharge is modelled. "
                "Further drilling is planned next season."
            ),
        }
        draft = lf.build_ch3_draft_from_item(item)
        report = pg.evaluate("CH3", draft=draft)
        failures = [row["criterion"] for row in report["breakdown"] if not row["passed"]]
        self.assertEqual(failures, [], failures)
        self.assertEqual(report["score"], 100)
        self.assertTrue(report["ok"])

    def test_ch3_base_gate_still_fails_without_a_loadable_identity(self):
        """The loader must be load-bearing, not a free pass."""
        from scripts import ch3_live_feed as lf

        draft = lf.build_ch3_draft_from_item({
            "title": "Researchers map ancient groundwater beneath the Sahara",
            "url": "https://example.test/ancient-water",
            "source_name": "Example Research Desk",
            "summary": "A survey team mapped deep groundwater across the Sahara.",
        })
        with mock.patch.object(pg, "_load_ch3_voice_identity", return_value=None):
            report = pg.evaluate("CH3", draft=draft)
        base = next(row for row in report["breakdown"] if row["criterion"] == "base_quality_gate_pass")
        self.assertFalse(base["passed"])
        self.assertFalse(report["ok"])

    def test_ch3_voice_identity_loader_refuses_symlinks_and_escapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            real = root / "outside.json"
            real.write_text(json.dumps({"host_name": "x", "voice_id": "y"}), encoding="utf-8")
            link = root / "config" / "ch3-voice-identity.json"
            link.symlink_to(real)
            self.assertIsNone(pg._load_ch3_voice_identity(root))
            self.assertIsNone(pg._load_ch3_voice_identity(root / "missing-root"))

    def test_ch3_voice_identity_loader_reads_the_repository_config(self):
        identity = pg._load_ch3_voice_identity()
        self.assertIsInstance(identity, dict)
        self.assertTrue(str(identity.get("voice_id") or "").strip())

    def test_length_fit_prefers_measured_duration_over_draft_estimate(self):
        # Measured render duration in extra wins even when the draft disagrees.
        self.assertTrue(pg._check_length_fit({"duration_seconds": 400.0},
                                             {"duration_seconds": 45.0}))
        self.assertFalse(pg._check_length_fit({"duration_seconds": 45.0},
                                              {"duration_seconds": 400.0}))
        # Draft estimate is the fallback before a render exists.
        self.assertTrue(pg._check_length_fit({"duration_seconds": 36.0}, {}))
        # Booleans are not durations, and out-of-window values still fail.
        self.assertFalse(pg._check_length_fit({"duration_seconds": True}, {}))
        self.assertFalse(pg._check_length_fit({}, {}))
        self.assertFalse(pg._check_length_fit({"duration_seconds": 240.0}, {}))
        self.assertFalse(pg._check_length_fit({"duration_seconds": 4.0}, {}))

    def test_ch1_full_evidence_scores_100(self):
        # Build a tiny synthetic video pass via monkeypatched checks: use extra evidence
        # and patch the two file-based checks to simulate a valid master render.
        original_tech = pg._check_technical_render_qc
        original_audio = pg._check_audio_stream_mastered
        try:
            pg._check_technical_render_qc = lambda p, **kw: True
            pg._check_audio_stream_mastered = lambda p, **kw: True
            draft = {
                "topic_id": "unit-topic",
                "shots": [
                    {"shot_id": 1, "image": "scene_0:abc", "image_prompt": "noir, dark psychology visual metaphor for: fear"}
                ],
            }
            extra = {
                "scene_image_prompts": ["noir, dark psychology visual metaphor for: fear"],
                "narration_text": "This is Unfortunately Human. " + ("word " * 220) + "That is the mechanism.",
                "title": "A" * 40,
                "description": "D" * 50,
                "tags": ["darkpsychology"],
                "caption_chunks": 12,
            }
            r = pg.evaluate("CH1", video_path=ROOT / "state", draft=draft, extra=extra)
            self.assertTrue(r["ok"], r["breakdown"])
            self.assertEqual(r["score"], 100)
            self.assertEqual(r["verdict"], "PREMIUM_100")
        finally:
            pg._check_technical_render_qc = original_tech
            pg._check_audio_stream_mastered = original_audio

    def test_ch1_missing_theme_fails_closed(self):
        original_tech = pg._check_technical_render_qc
        original_audio = pg._check_audio_stream_mastered
        try:
            pg._check_technical_render_qc = lambda p, **kw: True
            pg._check_audio_stream_mastered = lambda p, **kw: True
            draft = {"shots": [{"image_prompt": "generic city view"}]}
            extra = {
                "scene_image_prompts": ["generic city view"],
                "narration_text": "word " * 300,
                "title": "T" * 30,
                "description": "D" * 50,
                "tags": ["x"],
                "caption_chunks": 5,
            }
            r = pg.evaluate("CH1", video_path=ROOT / "state", draft=draft, extra=extra)
            self.assertFalse(r["ok"])
            self.assertLess(r["score"], 100)
        finally:
            pg._check_technical_render_qc = original_tech
            pg._check_audio_stream_mastered = original_audio

    def test_record_and_latest_per_channel(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / "premium-audit.json"
            pg.record_audit({"channel": "CH3", "ok": True, "score": 100, "verdict": "PREMIUM_100"}, state_path=sp)
            pg.record_audit({"channel": "CH3", "ok": False, "score": 80, "verdict": "NOT_PREMIUM_80"}, state_path=sp)
            latest = pg.latest_per_channel(state_path=sp)
            self.assertEqual(latest["CH3"]["score"], 80)

    def test_cli_refuses_unknown_draft_gracefully(self):
        import subprocess
        proc = subprocess.run(
            ["python3", "scripts/empire_premium_grade_gate.py", "--channel", "CH1", "--draft", "/nonexistent.json"],
            capture_output=True, text=True, timeout=30, cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("unreadable draft", proc.stdout)


if __name__ == "__main__":
    unittest.main()
