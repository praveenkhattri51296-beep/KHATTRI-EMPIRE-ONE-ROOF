import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];DATA=ROOT/'toonbaazi/production/episodes/tb-s01e01/rights-evidence-intake-board.json'
class RightsIntakeBoardTests(unittest.TestCase):
 def test_builder_and_gate(self):
  for cmd in (['python3',str(ROOT/'scripts/build_rights_intake_board.py')],['python3',str(ROOT/'scripts/rights_intake_board_gate.py')]):
   result=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True,env={'PYTHONDONTWRITEBYTECODE':'1'});self.assertEqual(result.returncode,0,result.stdout+result.stderr)
 def test_all_planned_visuals_are_routed_without_fabricated_clearance(self):
  board=json.loads(DATA.read_text());self.assertEqual(board['process_completion_score'],100);self.assertEqual(board['planned_visual_count'],63);self.assertEqual(len(board['planned_visual_assets']),63);self.assertEqual(len(board['categories']),6);self.assertTrue(all('policy_rights' in row['responsible_roles'] for row in board['categories']));self.assertTrue(all(row['final_asset_sha256'] is None and row['lawful_basis'] is None and row['evidence_reference'] is None for row in board['planned_visual_assets']));self.assertIsNone(board['final_clearance_score']);self.assertIsNone(board['team_execution_score']);self.assertEqual(board['verified_rights_items'],0)
if __name__=='__main__':unittest.main()
