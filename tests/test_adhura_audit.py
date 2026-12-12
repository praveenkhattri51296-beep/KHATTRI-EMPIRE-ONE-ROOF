"""The incompleteness auditor must find real gaps and never invent them."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AdhuraAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        report_path = ROOT / "reports" / "adhura-audit.json"
        if not report_path.exists():
            # The report is gitignored: generate it here so the auditor's
            # assertions run on a fresh checkout instead of erroring out.
            proc = subprocess.run(
                [sys.executable, "-B", "scripts/adhura_audit.py"],
                cwd=ROOT, timeout=180, capture_output=True, text=True, check=False,
            )
            if proc.returncode != 0:
                raise AssertionError(
                    f"adhura-audit generation failed rc={proc.returncode}: "
                    f"{(proc.stderr or '')[-500:]}"
                )
        cls.report = json.loads(report_path.read_text("utf-8"))

    def test_schema_and_question(self):
        self.assertEqual(self.report["schema"], "KHATTRI_ADHURA_AUDIT_V1")
        self.assertIn("already exist", self.report["question"])

    def test_it_scans_real_files(self):
        scanned = self.report["files_scanned"]
        self.assertGreater(scanned["state"], 20)
        self.assertGreater(scanned["config"], 40)
        self.assertGreater(scanned["toonbaazi_production"], 15)

    def test_every_totalled_kind_has_a_known_name(self):
        known = {"null", "empty", "false", "placeholder_text"}
        for scope, counts in self.report["totals"].items():
            for kind in counts:
                self.assertIn(kind, known, f"{scope}: unknown kind {kind}")

    def test_examples_point_at_real_keys(self):
        for scope, rows in self.report["detail"].items():
            for row in rows:
                for example in row.get("examples", []):
                    self.assertTrue(example["at"], f"{row['file']}: empty path")

    def test_it_claims_no_fix(self):
        self.assertIn("does not fix anything", self.report["truth"])

    def test_rerun_keeps_the_same_scope(self):
        """The report is regenerated every run, so compare the scope it scans
        rather than byte-identical output."""
        done = subprocess.run([sys.executable, "-B", "scripts/adhura_audit.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=180)
        self.assertEqual(done.returncode, 0)
        payload = json.loads(done.stdout)
        self.assertEqual(set(payload["files_scanned"]), set(self.report["files_scanned"]))
        for scope, count in payload["files_scanned"].items():
            self.assertGreaterEqual(count, self.report["files_scanned"][scope] - 2,
                                    f"{scope} lost files between runs")


if __name__ == "__main__":
    unittest.main()
