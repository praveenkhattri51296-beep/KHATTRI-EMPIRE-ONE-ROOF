import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class ScratchVoiceGateTests(unittest.TestCase):
 def test_audio_exists_without_fake_performance_claim(self):
  r=subprocess.run(['python3',str(ROOT/'scripts/scratch_voice_gate.py')],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr);x=json.loads(r.stdout)
  self.assertTrue(x['ok']);self.assertEqual(x['clips'],8);self.assertFalse(x['human_listening']);self.assertFalse(x['table_read_passed']);self.assertIsNone(x['performance_score'])
 def test_review_page_exposes_scratch_boundary(self):
  page=(ROOT/'toonbaazi/production/episodes/tb-s01e01/scratch-table-read/review.html').read_text()
  self.assertEqual(page.count('<audio controls'),8);self.assertIn('owner-selected nahi',page);self.assertIn('final use prohibited',page)
if __name__=='__main__':unittest.main()
