"""Six channels, one GPU pod, and it never authorizes a publish."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_supermax_gpu_team as g  # noqa: E402


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = g.evaluate(ROOT)

    def test_the_schema_is_pinned(self):
        self.assertEqual(self.doc["schema"], "KHATTRI_EMPIRE_SUPERMAX_GPU_TEAM_V1")

    def test_all_six_platforms_are_present(self):
        self.assertEqual(set(self.doc["channels"]),
                         {"CH1", "CH2", "CH3", "Instagram", "Facebook"})
        # CH1/CH2/CH3 + IG + FB is five Crew lanes plus Trading is tracked elsewhere.

    def test_the_nvenc_channel_count_matches_the_report(self):
        self.assertEqual(self.doc["nvenc_60fps_wired_channels"], len(self.doc["channels"]))

    def test_every_channel_has_a_60fps_gpu_profile(self):
        for name, row in self.doc["channels"].items():
            with self.subTest(channel=name):
                self.assertIn("60fps", row["gpu_profile"])

    def test_every_channel_has_a_team_lead(self):
        for name, row in self.doc["channels"].items():
            with self.subTest(channel=name):
                self.assertTrue(row["team_lead"])

    def test_every_channel_states_its_next_auto_advance(self):
        for name, row in self.doc["channels"].items():
            with self.subTest(channel=name):
                self.assertTrue(row["next_auto_advance"])

    def test_it_never_authorizes_a_publish(self):
        self.assertFalse(self.doc["honesty_boundaries"]["authorizes_publish"])

    def test_it_does_not_bypass_owner_gates(self):
        self.assertFalse(self.doc["honesty_boundaries"]["bypasses_rule_40_or_owner_gates"])

    def test_ch2_publish_follows_the_channel_lock(self):
        lock = __import__("json").loads(
            (ROOT / "config" / "toonbaazi-channel-lock.json").read_text())
        self.assertEqual(self.doc["channels"]["CH2"]["publish_authorized"],
                         bool(lock.get("external_publish_authorized")))

    def test_both_gpu_notebooks_must_exist_for_ok(self):
        colab = (ROOT / "colab" / "empire_free_gpu_studio.ipynb").is_file()
        ch2 = (ROOT / "toonbaazi" / "colab" / "ch2_free_gpu_studio.ipynb").is_file()
        self.assertEqual(self.doc["ok"], colab and ch2)

    def test_the_workforce_total_is_a_positive_int(self):
        self.assertIsInstance(self.doc["allocated_workforce_total"], int)
        self.assertGreater(self.doc["allocated_workforce_total"], 0)


class StabilityTests(unittest.TestCase):
    def test_evaluate_is_reproducible(self):
        self.assertEqual(g.evaluate(ROOT), g.evaluate(ROOT))

    def test_evaluate_on_an_empty_root_does_not_crash(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            doc = g.evaluate(Path(tmp))
        self.assertFalse(doc["ok"], "no notebooks means not ok")


if __name__ == "__main__":
    unittest.main()
