import json
import subprocess
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/"toonbaazi/production/episodes/tb-s01e01/packaging-tournament-v1.json"


class PackagingPreflightTests(unittest.TestCase):
    def test_tournament_math_promise_and_evidence_cap_are_exact(self):
        result=subprocess.run(["python3",str(ROOT/"scripts/packaging_preflight.py")],cwd=ROOT,capture_output=True,text=True,check=False)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        report=json.loads((ROOT/"reports/packaging-preflight.json").read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertEqual(report["title_candidates"],6)
        self.assertEqual(report["thumbnail_candidates"],4)
        self.assertEqual(report["evidence_cap"],80)
        self.assertEqual(report["recommended_pair"]["state"],"page_recommendation_not_owner_approved")
        self.assertFalse(report["rendered_thumbnail_exists"])
        self.assertFalse(report["audience_sample_exists"])
        self.assertFalse(report["owner_approved"])

    def test_packaging_never_invents_ctr_mobile_test_or_owner_approval(self):
        data=json.loads(SOURCE.read_text(encoding="utf-8"))
        self.assertEqual(sum(data["score_dimensions"].values()),100)
        for row in data["title_candidates"]+data["thumbnail_candidates"]:
            self.assertEqual(row["raw_score"],sum(row["scores"].values()))
            self.assertEqual(row["reported_score"],min(row["raw_score"],data["evidence_cap"]))
            self.assertTrue(row["promise_scenes"])
        self.assertTrue(all(row["focal_elements"]<=3 for row in data["thumbnail_candidates"]))
        self.assertTrue(all(row["result"]=="pending_no_sample" for row in data["preregistered_future_tests"]))
        self.assertTrue(all(value is False for value in data["boundaries"].values()))

    def test_packaging_step_is_legacy_pr64_only(self):
        workflow=(ROOT/".github/workflows/control-plane.yml").read_text(encoding="utf-8")
        audit=workflow.split("\n  audit:\n",1)[1].split("\n  scoped_pr:\n",1)[0]
        self.assertIn("if: ${{ github.event_name == 'pull_request' && github.event.pull_request.number == 64 }}",audit)
        self.assertIn("python scripts/packaging_preflight.py",audit)


if __name__=="__main__":unittest.main()
