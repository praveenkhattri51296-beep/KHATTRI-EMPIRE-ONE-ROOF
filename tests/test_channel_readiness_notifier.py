import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kit-source-v11.23" / "app" / "scripts"))
import channel_readiness_notifier as crn  # noqa: E402


class TestChannelReadinessNotifier(unittest.TestCase):
    def test_build_message_reports_ch1_ch2_and_live_gate_scores(self):
        workboard = {
            "score_lines": [
                {"name": "CH1 Unfortunately Human readiness", "earned": 83, "possible": 100, "state": "BLOCKED_OWNER_CONTROL"},
                {"name": "CH2 Toonbaazi mission readiness", "earned": 36, "possible": 100, "state": "PENDING_LAST_PRESERVED_PLANNING"},
            ]
        }
        voice_lock = {
            "cast": {
                "ROCKY": {"identity_state": "OWNER_CONFIRMED_LOCKED"},
                "KHATTRI": {"identity_state": "OWNER_CONFIRMED_LOCKED"},
                "GOLU": {"identity_state": "NO_USABLE_SAMPLE_IN_DRIVE"},
                "PROFESSOR": {"identity_state": "PENDING_OWNER_AUDITION"},
            }
        }
        live_gate_reports = {
            "CH3": {"earned": 0, "possible": 100, "state": "NOT_BUILT"},
            "Instagram": {"earned": 20, "possible": 100, "state": "IN_PROGRESS"},
            "Facebook": {"earned": 100, "possible": 100, "state": "GOD_TIER_100"},
        }
        msg = crn.build_readiness_message(workboard, voice_lock, live_gate_reports)
        self.assertIn("KHATTRI SUPREME V1", msg)
        self.assertIn("CH1 (YouTube): 83/100 [BLOCKED_OWNER_CONTROL]", msg)
        self.assertIn("CH2 (Toonbaazi): 36/100", msg)
        self.assertIn("voice cast: 2/4 locked", msg)
        self.assertIn("CH3: 0/100 [NOT_BUILT]", msg)
        self.assertIn("Instagram: 20/100 [IN_PROGRESS]", msg)
        self.assertIn("Facebook: 100/100 [GOD_TIER_100]", msg)

    def test_build_message_handles_missing_or_malformed_score_file(self):
        msg = crn.build_readiness_message({}, {})
        self.assertIn("CH1 (YouTube): UNKNOWN", msg)
        self.assertIn("CH2 (Toonbaazi): UNKNOWN", msg)
        self.assertIn("CH3: UNKNOWN (readiness gate missing or malformed)", msg)
        # No progression file was passed either, so Trading is honestly
        # unknown too -- never defaults to a score-like line.
        self.assertIn("Trading: UNKNOWN (progression file missing or malformed)", msg)

    def test_trading_is_always_a_fixed_locked_placeholder_never_a_score(self):
        progression = {
            "future_intake": {
                "trading": {
                    "state": "RESERVED_PENDING_OWNER_CONCEPT",
                    "active_work_line": False,
                    "automatic_action_allowed": False,
                }
            }
        }
        msg = crn.build_readiness_message({}, {}, progression=progression)
        self.assertIn(
            "Trading: RESERVED_PENDING_OWNER_CONCEPT "
            "[CANON-FINANCE LOCKED - no agent trading/finance action, ever]",
            msg,
        )
        # Never a ".../100" line -- that would wrongly imply a progression
        # path toward 100 exists for trading, which CANON-FINANCE forbids.
        self.assertNotIn("Trading: 0/100", msg)
        self.assertNotIn("Trading: 100/100", msg)

    def test_trading_with_active_work_line_true_is_reported_unknown_not_trusted(self):
        # A tampered/future file claiming trading is an active work line must
        # never be echoed as if it were a legitimate status -- same
        # fail-closed posture as the rest of this notifier.
        progression = {
            "future_intake": {
                "trading": {"state": "LIVE", "active_work_line": True, "automatic_action_allowed": True}
            }
        }
        msg = crn.build_readiness_message({}, {}, progression=progression)
        self.assertIn("Trading: UNKNOWN (progression file missing or malformed)", msg)
        self.assertNotIn("Trading: LIVE", msg)

    def test_notify_channels_once_sends_zero_network_calls_without_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ultimate-master-workboard.json").write_text(
                json.dumps({"score_lines": [
                    {"name": "CH1 x", "earned": 10, "possible": 100, "state": "X"},
                ]})
            )
            voice_dir = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
            voice_dir.mkdir(parents=True)
            (voice_dir / "voice-casting-lock.json").write_text(json.dumps({"cast": {}}))
            with patch.object(crn, "send_telegram_message") as mock_send:
                ok, msg = crn.notify_channels_once(root, env_path=None)
            mock_send.assert_not_called()
            self.assertFalse(ok)
            self.assertIn("CH1 (YouTube): 10/100 [X]", msg)
            # No scripts/ directory in this isolated root, so the live gates
            # are honestly reported as unavailable rather than faked as 0.
            self.assertIn("CH3: UNKNOWN (readiness gate missing or malformed)", msg)

    def test_notify_channels_once_against_real_repo_reports_live_gate_scores(self):
        # As of 2026-11-30: CH3 was pivoted to a standalone disclosed-AI
        # research-desk identity, decoupled from CH2's IP/voices/rights
        # entirely (config/ch3-content-direction.json,
        # config/ch3-voice-identity.json,
        # config/ch3-asset-rights-ledger.json), and has genuinely reached
        # all five of its own milestones. Instagram's content is likewise
        # original (not cross-posted from CH2), so it has no CH2 rights
        # dependency and has genuinely reached all five milestones via
        # scripts/instagram_asset_render_engine.py. Facebook still has
        # exactly four real milestones met and only the final (first-post,
        # blocked on CH2's real rights clearance) outstanding.
        with patch.object(crn, "send_telegram_message") as mock_send:
            ok, msg = crn.notify_channels_once(crn.REPO_ROOT, env_path=None)
        mock_send.assert_not_called()
        self.assertFalse(ok)
        # DELIBERATE CHANGE (2026-12-08): this expected CH3 at 100/100, but
        # CH3's fifth milestone is `first_asset_produced` and the committed
        # manifest's `video_path` (ch3/production/rendered/CH3-DRAFT-001.mp4)
        # does not exist -- ch3/production/rendered/* is gitignored. The gate
        # now withholds that milestone instead of scoring a paper-only claim,
        # so the honest live number is 80/100. CH3 returns to 100 the moment a
        # real render lands at the declared path.
        self.assertIn("CH3: 80/100 [IN_PROGRESS]", msg)
        self.assertIn("Instagram: 100/100 [GOD_TIER_100]", msg)
        self.assertIn("Facebook: 80/100 [IN_PROGRESS]", msg)
        self.assertIn(
            "Trading: RESERVED_PENDING_OWNER_CONCEPT "
            "[CANON-FINANCE LOCKED - no agent trading/finance action, ever]",
            msg,
        )


if __name__ == "__main__":
    unittest.main()
