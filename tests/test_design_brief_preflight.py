import json
import subprocess
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
EP=ROOT/"toonbaazi/production/episodes/tb-s01e01"

class DesignBriefPreflightTests(unittest.TestCase):
    def test_every_p0_asset_has_a_complete_rights_honest_brief(self):
        result=subprocess.run(["python3",str(ROOT/"scripts/design_brief_preflight.py")],cwd=ROOT,capture_output=True,text=True,check=False)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        report=json.loads((ROOT/"reports/design-brief-preflight.json").read_text(encoding="utf-8"))
        self.assertTrue(report["ok"]);self.assertEqual(report["p0_assets"],21);self.assertEqual(report["briefs"],21)
        self.assertFalse(report["assets_created"]);self.assertFalse(report["design_review_passed"]);self.assertFalse(report["rights_cleared"])
        data=json.loads((EP/"p0-asset-design-briefs-v1.json").read_text(encoding="utf-8"))
        board=json.loads((EP/"asset-production-board-v1.json").read_text(encoding="utf-8"))
        self.assertEqual({row["id"] for row in data["briefs"]},{row["id"] for row in board["assets"] if row["priority"]=="P0"})
        self.assertTrue(all(len(row["must_show"])>=3 and len(row["avoid"])>=2 and len(row["deliverables"])>=2 for row in data["briefs"]))
        self.assertTrue(all(value is False for value in data["boundaries"].values()))

    def test_design_brief_step_is_legacy_pr64_only(self):
        workflow=(ROOT/".github/workflows/control-plane.yml").read_text(encoding="utf-8")
        audit=workflow.split("\n  audit:\n",1)[1].split("\n  scoped_pr:\n",1)[0]
        self.assertIn("if: ${{ github.event_name == 'pull_request' && github.event.pull_request.number == 64 }}",audit)
        self.assertIn("python scripts/design_brief_preflight.py",audit)

if __name__=="__main__":unittest.main()
