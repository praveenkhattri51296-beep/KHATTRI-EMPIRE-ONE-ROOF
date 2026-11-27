import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autopilot.backtest import backtest
from autopilot.creative_engine import generate_battle, validate_battle
from autopilot.toonbaazi import audit, validate_episode, validate_season
from scripts import toonbaazi_sources
from scripts.build_ep01_cues import build as build_ep01_cues

ROOT = Path(__file__).resolve().parents[1]


class ToonbaaziCanonTests(unittest.TestCase):
    def setUp(self):
        self.bank = json.loads((ROOT / "toonbaazi/episodes.json").read_text())

    def test_repository_canon_passes_strict_audit(self):
        result = audit(ROOT)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["episodes"], 12)
        self.assertEqual(len(result["canon_digest"]), 64)

    def test_60_second_episode_is_never_long_form(self):
        job = copy.deepcopy(self.bank["jobs"][0])
        job["runtime_target_sec"] = 60
        self.assertTrue(any("runtime outside" in e for e in validate_episode(job)))

    def test_required_story_beat_is_fail_closed(self):
        job = copy.deepcopy(self.bank["jobs"][0])
        job["story_beats"].remove("relationship_cost")
        self.assertTrue(any("missing beats" in e for e in validate_episode(job)))

    def test_three_identical_payoff_owners_fail_balance(self):
        jobs = copy.deepcopy(self.bank["jobs"][:3])
        for job in jobs:
            job["payoff_owner"] = "Khattri"
        self.assertTrue(any("payoff owner repeats" in e for e in validate_season(jobs)))

    def test_proposals_are_not_silently_owner_approved(self):
        proposals = [j for j in self.bank["jobs"] if j["canon"] == "proposal"]
        self.assertTrue(proposals)
        self.assertTrue(all(j["approval"] == "not_approved" for j in proposals))

    def test_200_option_battle_is_deterministic_and_evidence_honest(self):
        first = generate_battle(ROOT, "tb-s01e01", 200)
        second = generate_battle(ROOT, "tb-s01e01", 200)
        self.assertEqual(first["candidate_digest"], second["candidate_digest"])
        self.assertEqual(first["generated"], 200)
        self.assertEqual(validate_battle(first), [])
        self.assertTrue(all(x["structural_preflight"] <= 84 for x in first["shortlist"]))
        self.assertTrue(all(x["predicted_views"] is None for x in first["shortlist"]))
        self.assertTrue(all(x["artistic_quality_score"] is None for x in first["shortlist"]))

    def test_battle_rejects_fake_prediction_and_out_of_range_count(self):
        with self.assertRaises(ValueError):
            generate_battle(ROOT, "tb-s01e01", 99)
        result = generate_battle(ROOT, "tb-s01e01", 100)
        result["shortlist"][0]["predicted_views"] = 100_000_000
        self.assertIn("views must not be predicted without an observed model", validate_battle(result))

    def test_backtest_rejects_lookahead_and_waits_for_real_sample(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / "state").mkdir()
            (root / "state/creative-hypotheses.json").write_text(json.dumps({"hypotheses": [{
                "slug": "one", "registered_at": "2026-01-03T00:00:00Z", "prediction": {"ctr": 6.0}
            }]}))
            (root / "state/analytics.json").write_text(json.dumps({"videos": [{
                "slug": "one", "published_at": "2026-01-02T00:00:00Z", "ctr": 7.0, "impressions": 1000
            }]}))
            result = backtest(root)
            self.assertEqual(result["status"], "waiting-data")
            self.assertEqual(result["matched"], 0)
            self.assertIn("look-ahead", result["rejected"][0]["reason"])

    def test_backtest_defers_bad_rows_and_does_not_double_count_ambiguous_matches(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state"
            state.mkdir()
            h = {"registered_at": "2026-01-01T00:00:00Z", "prediction": {"ctr": 4}}
            v = {"published_at": "2026-01-02T00:00:00Z", "ctr": 5}
            hypotheses = [None, {**h, "slug": "clean"}, {**h, "slug": "duplicate"},
                          {**h, "slug": "unknown-time", "registered_at": "2026-01-01T00:00:00-00:00"},
                          {**h, "slug": "invalid-metric", "prediction": {"ctr": True}},
                          {**h, "slug": "nan-metric", "prediction": {"ctr": float("nan")}}]
            observations = ["bad", *[{**v, "slug": key} for key in
                                      ("clean", "duplicate", "duplicate", "unknown-time", "invalid-metric", "nan-metric")]]
            (state / "creative-hypotheses.json").write_text(json.dumps({"hypotheses": hypotheses}))
            (state / "analytics.json").write_text(json.dumps({"videos": observations}))
            result = backtest(root)
            self.assertEqual(result["matched"], 1)
            self.assertEqual(result["mean_absolute_error"], 1.0)
            self.assertEqual(result["status"], "waiting-data")
            self.assertEqual({row["key"] for row in result["rejected"]}, {"duplicate", "unknown-time"})

    def test_backtest_replays_local_snapshot_after_truncated_input_without_writing_it(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state"
            state.mkdir()
            hypotheses = [{"slug": str(i), "registered_at": "2026-01-01T05:30:00+05:30",
                           "prediction": {"ctr": 4}} for i in range(5)]
            videos = [{"slug": str(i), "published_at": "2026-01-02T00:00:00Z", "ctr": 5} for i in range(5)]
            (state / "creative-hypotheses.json").write_text(json.dumps({"hypotheses": hypotheses}))
            snapshot = state / "analytics.json"
            snapshot.write_bytes(b"null")  # An invalid snapshot may be present after an outage.
            self.assertEqual(backtest(root)["matched"], 0)
            self.assertEqual(snapshot.read_bytes(), b"null")
            recovered = json.dumps({"videos": videos}).encode()
            snapshot.write_bytes(recovered)
            # Approved replay of cached inputs is not part of the live release.
            receipt = root / "reports" / "v1-release-evidence.json"
            receipt.parent.mkdir()
            blocked = b'{"one_tap":"HOLD","exact_head_hosted_ci":false,"native_readback_verified":false}'
            receipt.write_bytes(blocked)
            first = backtest(root)
            self.assertEqual((first["matched"], first["status"]), (5, "calibrated"))
            with patch("socket.create_connection", side_effect=AssertionError("cached replay must stay offline")):
                self.assertEqual(first, backtest(root))
            self.assertEqual(receipt.read_bytes(), blocked)
            self.assertEqual(snapshot.read_bytes(), recovered)

    def test_backtest_does_not_count_one_imported_video_under_multiple_slugs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state"
            state.mkdir()
            aliases = [f"alias-{i}" for i in range(5)]
            keys = aliases + ["independent"]
            hypotheses = state / "creative-hypotheses.json"
            snapshot = state / "analytics.json"
            hypotheses.write_text(json.dumps({"hypotheses": [
                {"slug": key, "registered_at": "2026-01-01T00:00:00Z", "prediction": {"ctr": 4}}
                for key in keys
            ]}))
            original_hypotheses = hypotheses.read_bytes()

            def imported_video_rows(ids):
                return json.dumps({"source": "fixture.csv", "videos": [
                    {"video_id": video_id, "slug": key, "published_at": "2026-01-02T00:00:00Z",
                     "ctr": 5 if key == "independent" else 9}
                    for video_id, key in zip(ids, keys, strict=True)
                ]}).encode()

            ambiguous = imported_video_rows(["fixture_shared"] * len(aliases) + ["fixture_other"])
            snapshot.write_bytes(ambiguous)
            blocked = backtest(root)
            self.assertEqual((blocked["status"], blocked["matched"], blocked["mean_absolute_error"]),
                             ("waiting-data", 1, 1.0))
            self.assertEqual({row["key"] for row in blocked["rejected"]}, set(aliases))
            self.assertEqual(snapshot.read_bytes(), ambiguous)

            corrected = imported_video_rows([f"fixture_distinct_{i}" for i in range(len(keys))])
            snapshot.write_bytes(corrected)
            fresh = backtest(root)
            self.assertEqual((fresh["status"], fresh["matched"], fresh["rejected"]), ("calibrated", len(keys), []))
            self.assertEqual(fresh, backtest(root))
            self.assertEqual(snapshot.read_bytes(), corrected)
            self.assertEqual(hypotheses.read_bytes(), original_hypotheses)

    def test_backtest_same_slug_cannot_match_different_explicit_video_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state"
            state.mkdir()
            registered = {"registered_at": "2026-01-01T00:00:00Z", "prediction": {"ctr": 4}}
            published = {"published_at": "2026-01-02T00:00:00Z", "ctr": 5}
            (state / "creative-hypotheses.json").write_text(json.dumps({"hypotheses": [
                {**registered, "slug": "reused-slug", "video_id": "fixture_original"},
                {**registered, "slug": "same-video", "video_id": "fixture_exact"},
                {**registered, "slug": "slug-only"},
            ]}))
            (state / "analytics.json").write_text(json.dumps({"videos": [
                {**published, "slug": "reused-slug", "video_id": "fixture_different"},
                {**published, "slug": "same-video", "video_id": "fixture_exact"},
                {**published, "slug": "slug-only", "video_id": "fixture_slug_only"},
            ]}))
            report = backtest(root)
            self.assertEqual((report["matched"], report["mean_absolute_error"]), (2, 1.0))
            self.assertEqual(report["rejected"], [
                {"key": "reused-slug", "reason": "matched key refers to different video IDs"},
            ])

    def test_backtest_defers_ambiguous_json_snapshot_and_replays_clean_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state"
            state.mkdir()
            hypotheses = state / "creative-hypotheses.json"
            analytics = state / "analytics.json"
            h = {"registered_at": "2026-01-01T00:00:00Z", "prediction": {"ctr": 4}}
            v = {"published_at": "2026-01-02T00:00:00Z", "ctr": 5}
            h_bytes = json.dumps({"hypotheses": [{**h, "slug": str(i)} for i in range(5)]}).encode()
            v_bytes = json.dumps({"videos": [{**v, "slug": str(i)} for i in range(5)]}).encode()
            hypotheses.write_bytes(h_bytes)
            analytics.write_bytes(v_bytes)
            valid = backtest(root)
            self.assertEqual((valid["status"], valid["matched"]), ("calibrated", 5))

            published = b'"published_at": "2026-01-02T00:00:00Z"'
            for path, clean, ambiguous in (
                (hypotheses, h_bytes, b'{"hypotheses": [], ' + h_bytes[1:]),
                (analytics, v_bytes, v_bytes.replace(
                    published, b'"published_at": "2025-12-31T00:00:00Z", ' + published, 1)),
            ):
                with self.subTest(snapshot=path.name):
                    self.assertNotEqual(ambiguous, clean)
                    # The earlier value is lost unless decoding checks for duplicates.
                    self.assertEqual(json.loads(ambiguous), json.loads(clean))
                    path.write_bytes(ambiguous)
                    try:
                        held = backtest(root)
                        self.assertEqual((held["status"], held["matched"], held["mean_absolute_error"]),
                                         ("waiting-data", 0, None))
                        self.assertEqual(path.read_bytes(), ambiguous)
                    finally:
                        path.write_bytes(clean)
                    self.assertEqual(backtest(root), valid)
            self.assertEqual(hypotheses.read_bytes(), h_bytes)
            self.assertEqual(analytics.read_bytes(), v_bytes)

    def test_exact_owner_name_is_locked_without_faking_live_channel_deployment(self):
        brand=json.loads((ROOT/"toonbaazi/brand.json").read_text())
        canon=json.loads((ROOT/"toonbaazi/series-canon.json").read_text())
        exact="TOONBAAZI ULTIMATE EXTREME GOD TIER"
        self.assertEqual(brand["master_brand"],exact)
        self.assertEqual(brand["production_system_name"],exact)
        self.assertEqual(brand["public_brand_name"],"Toonbaazi")
        self.assertEqual(canon["system_name"],exact)
        self.assertEqual(canon["public_brand_name"],"Toonbaazi")
        self.assertEqual(canon["status"],"owner_named_working_canon")
        self.assertNotIn("hybrid_dna_v1",canon["inherits"])
        self.assertIn("historical measurement input only",canon["canon_basis"]["legacy_hybrid_status"])
        self.assertIn("same-but-different imitation target",canon["originality_lock"]["forbidden"])
        self.assertFalse((ROOT/"toonbaazi/hybrid-v2.json").exists())
        self.assertIn("channel control",brand["naming_rule"])
        self.assertIn("clearance",brand["naming_rule"])
        self.assertIn("pending external facts",brand["truth"])

    def test_owner_creative_lock_protects_khattri_without_copy_or_favoritism(self):
        lock=json.loads((ROOT/"toonbaazi/owner-creative-lock.json").read_text())
        constitution=json.loads((ROOT/"toonbaazi/creative-constitution.json").read_text())
        references=json.loads((ROOT/"toonbaazi/reference-lessons.json").read_text())
        self.assertEqual(lock["canonical_name"],"TOONBAAZI ULTIMATE EXTREME GOD TIER")
        self.assertIn("No owner humiliation",lock["non_negotiables"]["khattri"])
        self.assertIn("Do not weaken others",lock["non_negotiables"]["ensemble"])
        self.assertIn("celebrity",constitution["khattri_lock"]["aura_rule"])
        self.assertIn("never the next episode mandate",references["anti_fixation_rule"])
        self.assertTrue(any("Salman Khan" in row["label"] for row in references["references"]))
        self.assertTrue(any("KGF" in row["label"] for row in references["references"]))

    def test_reality_check_board_totals_100_and_stays_fail_closed(self):
        board=json.loads((ROOT/"toonbaazi/production/reality-check-board.json").read_text())
        score=board["scorecard"]
        self.assertEqual(sum(row["points"] for row in score["categories"]),100)
        self.assertIsNone(score["current_score"])
        self.assertFalse(board["release_ready"])
        self.assertTrue({"red_team","originality_guard","policy_rights","character_director","final_editor"}.issubset(board["independence"]["members"]))
        self.assertTrue(any("not a guarantee" in rule for rule in score["rules"]))

    def test_khattri_is_owner_inspired_but_privacy_and_ensemble_locked(self):
        constitution = json.loads((ROOT / "toonbaazi/creative-constitution.json").read_text())
        lock = constitution["khattri_lock"]
        self.assertIn("fictionalized", lock["identity"])
        self.assertIn("Never expose", lock["privacy"])
        self.assertIn("not compulsory", lock["position"])
        self.assertIn("no character is weakened", lock["ensemble_rule"])

    def test_ep01_package_is_contiguous_long_form_and_fail_closed(self):
        package = ROOT / "toonbaazi/production/episodes/tb-s01e01"
        board = json.loads((package / "scene-board.json").read_text())
        review = json.loads((package / "review-status.json").read_text())
        decision = json.loads((package / "showrunner-decision.json").read_text())
        self.assertEqual(board["runtime_seconds"], 480)
        self.assertEqual(board["scenes"][0]["start"], 0)
        self.assertEqual(board["scenes"][-1]["end"], 480)
        self.assertTrue(all(a["end"] == b["start"] for a, b in zip(board["scenes"], board["scenes"][1:])))
        self.assertEqual(decision["selection_status"], "showrunner_recommendation_not_owner_approved")
        self.assertFalse(review["release_ready"])
        self.assertEqual(review["checks"]["owner_story_approval"], "not-approved")

    def test_ep01_script_preserves_foundation_without_compulsory_khattri_win(self):
        script = (ROOT / "toonbaazi/production/episodes/tb-s01e01/script-v1.md").read_text()
        self.assertIn("PYAAR, WI-FI AUR DHOKHA", script)
        self.assertIn("GOLU OWNS THE PAYOFF", script)
        self.assertNotIn("Khattri's signature mastermind reveal", script)
        self.assertGreaterEqual(len(script.split()), 900)

    def test_current_ep01_recording_cues_are_deterministic_and_legacy_audio_is_blocked(self):
        package=ROOT/"toonbaazi/production/episodes/tb-s01e01"
        tracked=json.loads((package/"dialogue-cues-v1.json").read_text())
        rebuilt=build_ep01_cues(ROOT)
        compatibility=json.loads((package/"source-compatibility.json").read_text())
        self.assertEqual(tracked,rebuilt)
        self.assertEqual(tracked["cue_count"],53)
        self.assertEqual(tracked["scenes"],10)
        self.assertEqual({row["scene"] for row in tracked["cues"]},{f"S{n:02d}" for n in range(1,11)})
        self.assertTrue(all(row["recording_state"]=="not_recorded" and row["rights_state"]=="unverified" for row in tracked["cues"]))
        self.assertEqual(compatibility["decision"],"foundation_only_not_direct_render_input")
        self.assertFalse(compatibility["compatibility"]["old_voice_clips_directly_reusable"])
        self.assertEqual(compatibility["locked_drive_foundation"]["runtime_seconds"],570)
        self.assertEqual(compatibility["current_derivative"]["runtime_seconds"],480)

    def test_layered_scores_language_and_adversarial_review_are_fail_closed(self):
        production=ROOT/"toonbaazi/production"
        evaluation=json.loads((production/"evaluation-system.json").read_text())
        protocol=json.loads((production/"adversarial-review-protocol.json").read_text())
        language=json.loads((production/"language-bible.json").read_text())
        cards=evaluation["separate_scorecards"]
        self.assertTrue(all(sum(card.get("dimensions",{}).values())==100 for card in cards if "dimensions" in card))
        self.assertEqual(len(protocol["passes"]),14)
        self.assertEqual(len({row["id"] for row in protocol["passes"]}),14)
        self.assertIn("protected-trait slur",language["hard_rejects"])
        self.assertIn("owner-directed humiliation",language["hard_rejects"])
        self.assertIn("celebrity/film dialogue imitation",language["hard_rejects"])
        self.assertIn("not maximum quantity",language["intent"])
        self.assertIn("broad intensity",language["owner_shorthand_interpretation"])
        self.assertIn("literal quota",language["owner_shorthand_interpretation"])
        self.assertIn("Japanese",language["language_identity"]["foreign_language"])
        self.assertTrue(language["original_slang_protocol"]["allowed"])
        self.assertIn("not a claim of independent human judges",evaluation["scoring_panel"]["type"])
        self.assertIn("changed candidate requires rescore",evaluation["scoring_panel"]["rules"])

    def test_anticipation_resolves_current_episode_and_never_guarantees_return(self):
        production=ROOT/"toonbaazi/production"
        bible=json.loads((production/"anticipation-bible.json").read_text())
        bridge=json.loads((production/"episodes/tb-s01e01/ultimate-battle/season-bridge-v1.json").read_text())
        self.assertEqual(sum(bible["scorecard_100"].values()),100)
        self.assertIn("No script can guarantee",bible["truth"])
        self.assertTrue(bridge["episode_1"]["resolved_promise"])
        self.assertEqual(bridge["episode_1"]["future_hook"],"ROUND TWO REQUIRES A CHIT")
        self.assertEqual(bridge["page_only_anticipation_score"]["reported"],84)
        self.assertIn("not evidence that viewers will wait",bridge["truth"])
        self.assertEqual(bridge["status"],"candidate_bridge_not_owner_approved_canon")

    def test_version_b_preflight_separates_historical_score_from_active_hash(self):
        base=ROOT/"toonbaazi/production/episodes/tb-s01e01/ultimate-battle"
        preflight=json.loads((base/"version-b-preflight-v1.json").read_text())
        comparison=json.loads((base/"comparison.json").read_text())
        candidate=(base/preflight["candidate_file"]).read_bytes()
        raw=sum(values["version_b"] for values in comparison["dimensions"].values())
        self.assertEqual(preflight["active_production_revision_sha256"],hashlib.sha256(candidate).hexdigest())
        self.assertEqual(preflight["historical_scored_baseline_sha256"],"50677a878fddc0855472be808603de137721fcdeab82998d6871afee1573d0c4")
        self.assertIsNone(preflight["active_production_revision_score"])
        self.assertFalse(preflight["score_transfer_to_active_revision"])
        self.assertEqual(preflight["idea_treatment_score"]["raw_comparative_score"],raw)
        self.assertEqual(preflight["idea_treatment_score"]["evidence_cap"],84)
        self.assertEqual(preflight["idea_treatment_score"]["reported_score"],min(raw,84))
        self.assertEqual(preflight["promotion"],"table_read_candidate_not_final_winner")
        self.assertFalse(preflight["release_ready"])

    def test_ultimate_battle_uses_owner_script_and_keeps_final_winner_open(self):
        base = ROOT / "toonbaazi/production/episodes/tb-s01e01/ultimate-battle"
        source = json.loads((base / "source-audit.json").read_text())
        treatments = json.loads((base / "treatments.json").read_text())
        comparison = json.loads((base / "comparison.json").read_text())
        self.assertEqual(source["owner_original"]["script_drive_id"], "1HVyVYMHK9FGPwV3ocfgmNoahVJZweOx8")
        self.assertGreaterEqual(len(treatments["treatments"]), 20)
        self.assertEqual(comparison["room_result"]["winner_on_paper"], "version_b")
        self.assertIsNone(comparison["room_result"]["winner_final"])
        self.assertGreater(len((base / "version-a-foundation-perfected.md").read_text().split()), 900)
        self.assertGreater(len((base / "version-b-event-level.md").read_text().split()), 900)

    def test_source_import_is_all_or_nothing_and_checksum_locked(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp); source = base / "source"; dest = base / "dest"
            source.mkdir(); (source / "one.txt").write_bytes(b"verified")
            manifest = {"sources": [
                {"role": "one", "name": "one.txt", "sha256": hashlib.sha256(b"verified").hexdigest()},
                {"role": "two", "name": "missing.txt", "sha256": hashlib.sha256(b"missing").hexdigest()},
            ]}
            manifest_path = base / "manifest.json"
            manifest_path.write_text(json.dumps(manifest))
            with patch.object(toonbaazi_sources, "MANIFEST", manifest_path), patch.object(toonbaazi_sources, "DEST", dest):
                self.assertEqual(toonbaazi_sources.main([str(source), "--import-verified"]), 1)
            self.assertFalse(dest.exists(), "partial source packs must never be imported")


if __name__ == "__main__":
    unittest.main()
