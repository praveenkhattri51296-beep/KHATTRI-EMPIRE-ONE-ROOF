"""Lineage lock: a changed candidate must never inherit an old score."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import creative_lineage_preflight as cl  # noqa: E402


class SourceOfTruthTests(unittest.TestCase):
    def test_the_scorecard_exists(self):
        self.assertTrue(cl.P.is_file())

    def test_sha_is_a_real_digest(self):
        self.assertRegex(cl.sha(ROOT / "README.md"), r"^[0-9a-f]{64}$")

    def test_load_parses_json(self):
        self.assertIsInstance(cl.load(cl.P), dict)


class PreflightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code = cl.main()
        cls.report = json.loads(cl.REPORT.read_text())

    def test_the_preflight_passes(self):
        self.assertEqual(self.code, 0, self.report["failures"])

    def test_no_score_is_inherited_by_the_active_candidate(self):
        self.assertIsNone(self.report["active_revision_score"])
        self.assertIsNone(self.report["team_execution_score"])
        self.assertIsNone(self.report["final_readiness_score"])

    def test_the_active_candidate_hash_is_recomputed(self):
        card = json.loads(cl.P.read_text())
        self.assertEqual(self.report["active_candidate_sha256"],
                         cl.sha(ROOT / card["active_candidate"]["path"]))

    def test_the_page_comparison_totals_are_summed_from_dimensions(self):
        comp = json.loads((ROOT / json.loads(cl.P.read_text())
                           ["ep01_page_comparison"]["source"]).read_text())
        for column in ("owner_original", "repository_v1", "version_a", "version_b"):
            with self.subTest(column=column):
                self.assertEqual(self.report["historical_page_scores"][column],
                                 sum(row[column] for row in comp["dimensions"].values()))

    def test_version_b_wins_on_paper(self):
        self.assertEqual(self.report["page_winner"], "version_b")

    def test_the_fixed_team_is_twenty_two_roles(self):
        self.assertEqual(self.report["team_roles"], 22)

    def test_governance_is_one_hundred(self):
        self.assertEqual(self.report["governance_score"], 100)

    def test_the_truth_line_forbids_score_inheritance(self):
        self.assertIn("no changed candidate inherits an old score",
                      self.report["truth"].lower())


class TamperTests(unittest.TestCase):
    def test_a_tampered_candidate_hash_would_fail(self):
        card = json.loads(cl.P.read_text())
        real = cl.sha(ROOT / card["active_candidate"]["path"])
        self.assertNotEqual(real, "0" * 64)
        self.assertEqual(card["active_candidate"]["sha256"], real,
                         "the scorecard must record the live candidate hash")

    def test_the_report_is_written_after_a_run(self):
        self.assertTrue(cl.REPORT.is_file())


class CliTests(unittest.TestCase):
    def test_it_exits_zero_as_a_script(self):
        done = subprocess.run([sys.executable, "-B", "scripts/creative_lineage_preflight.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout[-1500:])


if __name__ == "__main__":
    unittest.main()
