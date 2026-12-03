import os,subprocess,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];D=ROOT/'dashboard'
class OwnerControlPagesTests(unittest.TestCase):
 def test_builder_and_navigation(self):
  with tempfile.TemporaryDirectory() as tmp:
   env=dict(os.environ,OWNER_PAGES_DIR=tmp)
   r=subprocess.run(['python3',str(ROOT/'scripts/build_owner_control_pages.py')],cwd=ROOT,capture_output=True,text=True,env=env)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr)
  index=(D/'index.html').read_text()
  for page in ('voice-lab.html','team-work.html','score-proof.html'):
   self.assertTrue((D/page).is_file());self.assertIn('/'+page,index)
 def test_voice_page_rejects_auto_fallback_and_fake_score(self):
  page=(D/'voice-lab.html').read_text()
  self.assertIn('voice-46',page);self.assertIn('REJECT_IMMEDIATELY',page);self.assertIn('Final voice score',page);self.assertIn('NULL',page)
 def test_team_and_score_pages_keep_scope_truth(self):
  team=(D/'team-work.html').read_text();score=(D/'score-proof.html').read_text()
  self.assertIn('Registered roles',team);self.assertIn('22',team);self.assertIn('OWNER',team)
  self.assertIn('Pre-voice preparation',score);self.assertIn('100/100',score);self.assertIn('100M outcome',score);self.assertIn('NULL',score)
if __name__=='__main__':unittest.main()
