"""Premium grade gate: deterministic 100/100 or fail-closed, honest scores."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "deployment/tests"))

from scripts import empire_premium_grade_gate as pg  # noqa: E402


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
