"""Premium grade gate: deterministic 100/100 or fail-closed, honest scores."""
import hashlib
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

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
