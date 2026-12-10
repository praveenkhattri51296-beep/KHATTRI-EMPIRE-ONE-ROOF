"""The score must be computed from evidence and must never round up."""
from __future__ import annotations

import importlib
import json
import subprocess
import sys
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class EmpireScoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        done = subprocess.run([sys.executable, "-B", "scripts/overall_empire_score.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=600)
        cls.code = done.returncode
        cls.doc = json.loads(done.stdout)

    def test_it_runs(self):
        self.assertEqual(self.code, 0)

    def test_schema_and_weights(self):
        self.assertEqual(self.doc["schema"], "KHATTRI_OVERALL_EMPIRE_SCORE_V1")
        weights = self.doc["weights"]
        self.assertAlmostEqual(weights["content"] + weights["platform"], 1.0, places=6)

    def test_overall_is_the_weighted_inputs_not_a_guess(self):
        expected = round(self.doc["content_percent"] * self.doc["weights"]["content"]
                         + self.doc["platform_percent"] * self.doc["weights"]["platform"], 1)
        self.assertAlmostEqual(self.doc["overall_percent"], expected, places=1)

    def test_every_channel_has_seven_stages(self):
        for channel, cells in self.doc["grid"].items():
            with self.subTest(channel=channel):
                self.assertEqual(set(cells), set(self.doc["stages"]))

    def test_all_six_channels_are_present(self):
        self.assertEqual(set(self.doc["channel_scores"]),
                         {"CH1", "CH2", "CH3", "Instagram", "Facebook", "Trading"})

    def test_no_score_is_above_one_hundred(self):
        for key in ("overall_percent", "content_percent", "platform_percent"):
            self.assertLessEqual(self.doc[key], 100.0)
        for name, value in self.doc["channel_scores"].items():
            with self.subTest(channel=name):
                self.assertLessEqual(value, 100.0)

    def test_trading_is_locked_not_scored_as_finished(self):
        self.assertEqual(self.doc["grid"]["Trading"]["canon_and_lock"], True)
        self.assertEqual(self.doc["grid"]["Trading"]["render"], False)

    def test_it_states_where_the_number_comes_from(self):
        self.assertIn("real file", self.doc["truth"])

    def test_no_channel_cell_is_a_hand_written_false(self):
        """A stage that is always False regardless of evidence is not a check.

        On 2026-12-08 twenty-two of forty-two cells were literal `lambda: False`
        with no detector at all, and two pillars were hand-typed constants. The
        ones that must stay False are enumerated here so any new dead cell, or
        any accidental unfreezing of an owner boundary, fails loudly.
        """
        allowed_always_false = {
            # Owner GO pending: nothing may publish or claim audience without it.
            # CH1 is deliberately absent from this list: it is the one channel with
            # receipted, independently re-verified public videos, so its publish cell
            # now reads that evidence instead of being hard-coded false.
            ("CH2", "publish"), ("CH3", "publish"),
            ("Instagram", "publish"), ("Facebook", "publish"), ("Trading", "publish"),
            # CH1's audience cell is no longer hard-coded either: it reads a live
            # analytics sync and stays false until real views exist. The others
            # have no analytics lane at all yet.
            ("CH2", "measured_audience"),
            ("CH3", "measured_audience"), ("Instagram", "measured_audience"),
            ("Facebook", "measured_audience"), ("Trading", "measured_audience"),
            # Trading is canon-locked: every production stage is 0 on purpose.
            ("Trading", "script"), ("Trading", "assets_and_audio"),
            ("Trading", "render"), ("Trading", "qc_receipts"),
        }
        source = (ROOT / "scripts/overall_empire_score.py").read_text(encoding="utf-8")
        blocks = source.split('"canon_and_lock":')
        dead = []
        for channel in self.doc["grid"]:
            marker = f'    "{channel}": {{'
            start = source.index(marker)
            end = source.index("\n    },", start)
            body = source[start:end]
            for stage in self.doc["stages"]:
                if f'"{stage}": lambda: False' in body:
                    dead.append((channel, stage))
        self.assertEqual(set(dead), allowed_always_false)

    def test_pillar_scores_are_computed_not_typed(self):
        """No pillar may hold a literal score; each must be derived."""
        source = (ROOT / "scripts/overall_empire_score.py").read_text(encoding="utf-8")
        for name in self.doc["pillar_scores"]:
            with self.subTest(pillar=name):
                self.assertNotRegex(
                    source,
                    r'"' + name + r'": \{[^}]*"score": [0-9]',
                    f"{name} still has a hand-written numeric score",
                )

    def test_gate_pass_rate_is_judged_as_a_rate_not_as_a_boolean(self):
        """A measured percentage must never be scored with `is True`."""
        detail = self.doc["platform_detail"]
        rate = detail.get("gate_pass_rate")
        self.assertIsInstance(rate, float)
        self.assertGreaterEqual(rate, 0.0)
        # 4 booleans are true today; the rate cell must not be counted as false
        # merely because 81.1 is not the singleton True.
        true_booleans = sum(1 for k, v in detail.items()
                            if v is True and k != "gate_pass_rate")
        machine = [v for v in detail.values() if v is not None]
        expected = round(100.0 * (true_booleans + (1 if rate >= 100.0 else 0)) / len(machine), 1)
        self.assertAlmostEqual(self.doc["platform_percent"], expected, places=1)

    def test_declared_render_must_exist_on_disk(self):
        """The score's own render check must agree with the readiness gates."""
        helper = (ROOT / "scripts/overall_empire_score.py").read_text(encoding="utf-8")
        self.assertIn("def _render_media_exists", helper)
        # A manifest naming an absent file must not score a render.
        self.assertFalse(
            self._render_media_exists_for("does/not/exist/manifest.json")
        )

    def _render_media_exists_for(self, rel: str) -> bool:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "score_probe", ROOT / "scripts/overall_empire_score.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module._render_media_exists(rel)



class Ch1EvidenceCellTests(unittest.TestCase):
    """CH1's cells must read real evidence, not a hard-coded False.

    On 2026-12-10 CH1 scored 42.9 with publish/render false while three publicly
    verified videos sat receipted in state/. The cells were not measuring the
    channel, they were measuring nothing at all.
    """

    @classmethod
    def setUpClass(cls):
        module = importlib.import_module("scripts.overall_empire_score")
        cls.module = module

    def test_a_receipted_public_video_counts_and_a_bad_receipt_does_not(self):
        import tempfile
        from pathlib import Path as _Path
        from unittest.mock import patch

        good = {
            "schema": "CH1_PUBLISH_RECEIPT_V1",
            "verification": {"channel": "@unfortunatelyhuman_"},
            "videos": [{"video_id": "a", "visibility": "public"},
                       {"video_id": "b", "visibility": "public"}],
        }
        wrong_channel = dict(good, verification={"channel": "@someone_else"})
        private_only = dict(good, videos=[{"video_id": "c", "visibility": "private"}])
        with tempfile.TemporaryDirectory() as tmp:
            root = _Path(tmp) / "state" / "youtube-publish-receipts"
            root.mkdir(parents=True)
            (root / "ch1-good.json").write_text(json.dumps(good))
            (root / "ch1-wrong.json").write_text(json.dumps(wrong_channel))
            (root / "ch1-private.json").write_text(json.dumps(private_only))
            with patch.object(self.module, "ROOT", _Path(tmp)):
                self.assertEqual(self.module._ch1_published_video_count(), 2)

    def test_an_unobserved_bridge_is_not_a_script(self):
        from unittest.mock import patch
        with patch.object(self.module, "_run",
                          return_value={"observed_any_run": False, "rows": []}):
            with patch.object(self.module, "ROOT", self.module.ROOT):
                import tempfile
                from pathlib import Path as _Path
                with tempfile.TemporaryDirectory() as tmp:
                    with patch.object(self.module, "ROOT", _Path(tmp)):
                        self.assertIs(self.module._ch1_scripted(), False)

    def test_audience_needs_real_numbers_not_a_failed_or_zero_sync(self):
        """A failed token, or a zero-view sync, is a state, not audience evidence."""
        import tempfile
        from pathlib import Path as _Path
        from unittest.mock import patch
        cases = {
            "ok_with_views": ({"status": "OK", "channel_views": 12}, True),
            "ok_zero_views": ({"status": "OK", "channel_views": 0}, False),
            "token_failed": ({"status": "TOKEN_REFRESH_FAILED", "channel_views": 0}, False),
            "forbidden": ({"status": "YT_API_HTTP_403", "channel_views": 5}, False),
        }
        for name, (row, expected) in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                root = _Path(tmp) / "state"
                root.mkdir(parents=True)
                (root / "empire-analytics-summary.json").write_text(json.dumps({
                    "schema": "EMPIRE_ANALYTICS_SUMMARY_V1",
                    "mode": "LIVE_READONLY_SYNC",
                    "channels": {"CH1": row},
                }))
                with patch.object(self.module, "ROOT", _Path(tmp)):
                    self.assertIs(self.module._ch1_audience_observed(), expected)


if __name__ == "__main__":
    unittest.main()


class Ch1QcReceiptCellTests(unittest.TestCase):
    """The CH1 qc_receipts cell must read the answer the gate actually gives."""

    def test_a_verified_channel_counts_as_verified(self):
        from scripts import overall_empire_score as scoring

        with mock.patch.object(scoring, "_run", return_value={
            "overall": "READ_ONLY_VERIFIED", "readonly_control_ready": True,
        }):
            self.assertTrue(scoring.CHANNELS["CH1"]["qc_receipts"]())

    def test_attention_or_blocked_does_not_count(self):
        from scripts import overall_empire_score as scoring

        for overall in ("ATTENTION", "BLOCKED"):
            with mock.patch.object(scoring, "_run", return_value={
                "overall": overall, "readonly_control_ready": False,
            }):
                self.assertFalse(scoring.CHANNELS["CH1"]["qc_receipts"]())

    def test_an_unreadable_gate_is_not_a_pass(self):
        from scripts import overall_empire_score as scoring

        with mock.patch.object(scoring, "_run", return_value={}):
            self.assertFalse(scoring.CHANNELS["CH1"]["qc_receipts"]())
