import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];EP=ROOT/"toonbaazi/production/episodes/tb-s01e01"
class Ep01V2Tests(unittest.TestCase):
 def test_active_reconciliation_package_is_complete_and_old_work_survives(self):
  r=subprocess.run(["python3",str(ROOT/"scripts/build_ep01_v2_package.py")],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr)
  r=subprocess.run(["python3",str(ROOT/"scripts/ep01_v2_preflight.py")],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr)
  x=json.loads((ROOT/"reports/ep01-v2-preflight.json").read_text())
  self.assertTrue(x["ok"]);self.assertEqual((x["runtime_seconds"],x["scenes"],x["shots"],x["cues"]),(510,14,42,46));self.assertEqual(x["timing_pressure_shots"],0);self.assertTrue(x["prior_versions_preserved"]);self.assertFalse(x["final_story_approved"]);self.assertFalse(x["release_ready"])
  for p in ("script-v1.md","ultimate-battle/version-a-foundation-perfected.md","ultimate-battle/version-b-event-level.md"):self.assertTrue((EP/p).is_file())
 def test_latest_mix_and_language_direction_are_present_without_copy_authority(self):
  script=(EP/"script-v2.md").read_text();canon=json.loads((EP/"episode-canon-v2.json").read_text());language=json.loads((EP/"language-pass-comparison-v2.json").read_text())
  for marker in ("EVERY PHONE SAYS GOLU","BREAK THE SCRIPT","ROUND TWO REQUIRES A CHIT","Ye bakchodi band kar.","Bhaad mein ja."):self.assertIn(marker,script)
  self.assertIn("references remain abstract comparison only",canon["non_negotiables"])
  self.assertEqual(len(language["comparisons"]),3);self.assertTrue(all(x["selected_on_page"]=="selective" for x in language["comparisons"]));self.assertFalse(language["boundaries"]["claims_table_read_winner"])
 def test_v2_builder_and_preflight_are_in_ci(self):
  w=(ROOT/".github/workflows/control-plane.yml").read_text();self.assertIn("python scripts/build_ep01_v2_package.py",w);self.assertIn("python scripts/ep01_v2_preflight.py",w)
if __name__=="__main__":unittest.main()
