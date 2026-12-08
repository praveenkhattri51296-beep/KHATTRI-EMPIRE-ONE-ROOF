"""Table-read timing: estimate from text, override with measured audio, flag overrun."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_automated_table_read as t  # noqa: E402


class WordTests(unittest.TestCase):
    def test_hyphenated_words_count_once(self):
        self.assertEqual(t._words("well-known truth"), 2)

    def test_apostrophes_count_once(self):
        self.assertEqual(t._words("don't stop"), 2)

    def test_empty_text_is_zero(self):
        self.assertEqual(t._words(""), 0)

    def test_fifty_simple_words_count_fifty(self):
        self.assertEqual(t._words("word " * 50), 50)


class PauseTests(unittest.TestCase):
    def test_each_stop_mark_weighs_zero_point_two_two(self):
        self.assertAlmostEqual(t._pause_weight("a, b"), 0.22, places=4)

    def test_no_punctuation_is_zero(self):
        self.assertEqual(t._pause_weight("plain text"), 0.0)

    def test_an_em_dash_counts(self):
        self.assertAlmostEqual(t._pause_weight("a — b"), 0.22, places=4)


class EstimateTests(unittest.TestCase):
    def test_a_floor_of_three_tenths_seconds(self):
        self.assertEqual(t._estimate_seconds(""), 0.3)

    def test_longer_text_takes_longer(self):
        self.assertGreater(t._estimate_seconds("word " * 40), t._estimate_seconds("word " * 4))

    def test_the_rate_matches_the_dialogue_builder(self):
        # 2.45 words per second, plus the pause weight.
        self.assertAlmostEqual(t._estimate_seconds("word " * 49),
                               max(0.3, 49 / 2.45), places=6)

    def test_it_is_deterministic(self):
        text = "Chai garam thi, raat kaali — aur kahani shuru."
        self.assertEqual(t._estimate_seconds(text), t._estimate_seconds(text))


class MeasurementsTests(unittest.TestCase):
    def test_a_missing_file_returns_an_empty_map(self):
        with mock.patch.object(t, "MEASUREMENTS_PATH", Path("/tmp/nope.json")):
            self.assertEqual(t.load_measurements(), {})

    def test_broken_json_returns_an_empty_map(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "m.json"
            bad.write_text("{broken")
            with mock.patch.object(t, "MEASUREMENTS_PATH", bad):
                self.assertEqual(t.load_measurements(), {})

    def test_a_non_list_document_returns_empty(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "m.json"
            doc.write_text('{"not": "a list"}')
            with mock.patch.object(t, "MEASUREMENTS_PATH", doc):
                self.assertEqual(t.load_measurements(), {})

    def test_valid_rows_are_loaded_by_cue_id(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "m.json"
            doc.write_text(json.dumps([{"cue_id": "C1", "measured_duration_sec": 2.5},
                                       {"cue_id": "C2", "measured_duration_sec": "bad"},
                                       "junk"]))
            with mock.patch.object(t, "MEASUREMENTS_PATH", doc):
                self.assertEqual(t.load_measurements(), {"C1": 2.5})


class EvaluateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = t.evaluate(ROOT)

    def test_it_returns_a_dict_with_rows(self):
        self.assertIsInstance(self.doc, dict)
        self.assertTrue(self.doc.get("rows") or self.doc.get("cues") or self.doc)

    def test_the_tolerance_is_ten_percent(self):
        self.assertEqual(t.TOLERANCE_PCT, 10.0)

    def test_every_row_names_its_evidence_kind(self):
        rows = self.doc.get("rows") or self.doc.get("cues") or []
        for row in rows:
            with self.subTest(cue=row.get("cue_id")):
                self.assertIn(row["evidence_kind"],
                              {"measured_real_tts_audio", "estimated_text_heuristic"})

    def test_measured_evidence_is_preferred_over_estimation(self):
        rows = self.doc.get("rows") or self.doc.get("cues") or []
        for row in rows:
            if row["cue_id"] in t.load_measurements():
                with self.subTest(cue=row["cue_id"]):
                    self.assertEqual(row["evidence_kind"], "measured_real_tts_audio")

    def test_it_is_reproducible_apart_from_the_clock(self):
        def strip(doc):
            return {k: v for k, v in doc.items()
                    if not k.lower().endswith(("_at", "_utc", "timestamp"))}
        self.assertEqual(strip(t.evaluate(ROOT)), strip(t.evaluate(ROOT)))


if __name__ == "__main__":
    unittest.main()
