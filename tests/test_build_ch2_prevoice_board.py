"""The CH2 pre-voice board must exist, be reproducible and stay locked."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "toonbaazi/production/episodes/tb-s01e01/ch2-pre-voice-master-board.json"


class BuilderTests(unittest.TestCase):
    def test_load_reads_the_script_quietly(self):
        doc = __import__("importlib").import_module("scripts.build_ch2_prevoice_board")
        self.assertTrue(callable(doc.load))

    def test_load_on_a_missing_file_raises(self):
        import importlib
        mod = importlib.import_module("scripts.build_ch2_prevoice_board")
        with self.assertRaises(Exception):
            mod.load("definitely/not/here.json")

    def test_the_builder_runs(self):
        done = subprocess.run([sys.executable, "-B", "scripts/build_ch2_prevoice_board.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])


class BoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, "-B", "scripts/build_ch2_prevoice_board.py"],
                       cwd=ROOT, capture_output=True, text=True, timeout=300)

    def test_the_board_is_written(self):
        self.assertTrue(BOARD.is_file())

    def test_the_board_is_valid_json(self):
        self.assertIsInstance(json.loads(BOARD.read_text()), (dict, list))

    def test_the_board_never_claims_a_voice_is_ready(self):
        doc = json.loads(BOARD.read_text(encoding="utf-8"))
        blob = json.dumps(doc).lower()
        for claim in ('"voice_ready": true', '"voiced": true', '"final": true'):
            with self.subTest(claim=claim):
                self.assertNotIn(claim, blob)

    def test_the_voice_entry_stays_owner_gated(self):
        doc = json.loads(BOARD.read_text(encoding="utf-8"))
        blob = json.dumps(doc)
        self.assertIn("OWNER_GATED", blob)

    def test_the_board_is_deterministic(self):
        first = BOARD.read_bytes()
        subprocess.run([sys.executable, "-B", "scripts/build_ch2_prevoice_board.py"],
                       cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(first, BOARD.read_bytes())


if __name__ == "__main__":
    unittest.main()
