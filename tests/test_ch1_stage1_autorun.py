"""Tests for scripts/ch1_stage1_autorun.py.

Covers the orchestrator that wires pillar_package / igfb_prep / ctr_doctor /
exif_scrubber into the CH1 daily autopilot: every module must run, write its
report, and never raise -- even when inputs are missing or malformed.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import ch1_stage1_autorun as stage1


class DeriveThreeWordIdeaTests(unittest.TestCase):
    def test_exact_three_words_passthrough(self):
        self.assertEqual(stage1.derive_three_word_idea("Midnight Chai Mystery"), "Midnight Chai Mystery")

    def test_single_word_gets_padded_with_filler(self):
        idea = stage1.derive_three_word_idea("Gaslighting")
        self.assertEqual(len(idea.split()), 3)
        self.assertTrue(idea.startswith("Gaslighting"))

    def test_long_title_gets_trimmed(self):
        idea = stage1.derive_three_word_idea("Why People Always Lie About Everything")
        self.assertEqual(idea, "Why People Always")

    def test_empty_title_still_returns_three_words(self):
        idea = stage1.derive_three_word_idea("")
        self.assertEqual(len(idea.split()), 3)


class RunTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.runtime_dir = Path(self._tmp.name) / "runtime" / "ch1-autopilot"

    def test_all_four_modules_run_and_write_reports(self):
        result = stage1.run(self.runtime_dir, "Gaslighting")
        self.assertTrue(result["pillar_package"]["ok"])
        self.assertTrue(result["igfb_prep"]["ok"])
        self.assertTrue(result["ctr_doctor"]["ok"])
        self.assertTrue(result["exif_scrubber"]["ok"])
        for name in ("pillar-package.json", "igfb-prep.json", "ctr-rescue-plan.json", "exif-scrub-receipts.json"):
            self.assertTrue((self.runtime_dir / "stage1" / name).is_file(), name)

    def test_no_analytics_file_reports_unknown_not_fabricated_ok(self):
        result = stage1.run(self.runtime_dir, "Gaslighting")
        plan = json.loads((self.runtime_dir / "stage1" / "ctr-rescue-plan.json").read_text())
        self.assertEqual(plan["analytics_state"], "missing")
        self.assertEqual(result["ctr_doctor"]["analytics_state"], "missing")

    def test_zero_network_and_zero_publish_claims_in_every_report(self):
        stage1.run(self.runtime_dir, "Gaslighting")
        pillar = json.loads((self.runtime_dir / "stage1" / "pillar-package.json").read_text())
        igfb = json.loads((self.runtime_dir / "stage1" / "igfb-prep.json").read_text())
        ctr = json.loads((self.runtime_dir / "stage1" / "ctr-rescue-plan.json").read_text())
        for doc in (pillar, igfb, ctr):
            self.assertEqual(doc["network_calls"], 0)
            self.assertFalse(doc["publish_authorized"])

    def test_no_images_dir_exif_scrubber_is_a_safe_noop(self):
        result = stage1.run(self.runtime_dir, "Gaslighting")
        self.assertEqual(result["exif_scrubber"]["files_seen"], 0)
        self.assertEqual(result["exif_scrubber"]["scrubbed"], 0)

    @staticmethod
    def _minimal_valid_png() -> bytes:
        import struct
        import zlib

        def chunk(ctype: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)

        sig = b"\x89PNG\r\n\x1a\n"
        ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
        raw = b"\x00" + b"\xff\x00\x00"  # filter byte 0 + one red pixel
        idat = zlib.compress(raw)
        return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")

    def test_images_present_get_scrubbed(self):
        images_dir = self.runtime_dir / "images"
        images_dir.mkdir(parents=True)
        (images_dir / "thumb.png").write_bytes(self._minimal_valid_png())
        result = stage1.run(self.runtime_dir, "Gaslighting")
        self.assertEqual(result["exif_scrubber"]["files_seen"], 1)
        receipts = json.loads((self.runtime_dir / "stage1" / "exif-scrub-receipts.json").read_text())
        self.assertEqual(len(receipts["receipts"]), 1)
        self.assertTrue((self.runtime_dir / "stage1" / "scrubbed").exists())

    def test_one_module_exception_does_not_stop_the_others(self):
        with mock.patch.object(stage1.pillar_package, "build_package", side_effect=RuntimeError("boom")):
            result = stage1.run(self.runtime_dir, "Gaslighting")
        self.assertFalse(result["pillar_package"]["ok"])
        self.assertIn("exception", result["pillar_package"]["reason"])
        self.assertTrue(result["igfb_prep"]["ok"])
        self.assertTrue(result["ctr_doctor"]["ok"])
        self.assertTrue(result["exif_scrubber"]["ok"])


if __name__ == "__main__":
    unittest.main()
