import json
import subprocess
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class LockedWorkLedgerTests(unittest.TestCase):
 def test_verifier_and_complete_recall(self):
  r=subprocess.run(['python3',str(ROOT/'scripts/locked_work_ledger.py'),'--verify'],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr);x=json.loads(r.stdout)
  self.assertTrue(x['ok']);self.assertEqual(x['locked_items'],11);self.assertEqual(x['pending_items'],8)
  self.assertEqual(x['recall_phrase'],'locked work dikhao')
 def test_mobile_screen_and_api_are_wired(self):
  page=(ROOT/'dashboard/lock-screen.html').read_text(encoding='utf-8')
  server=(ROOT/'autopilot/server.py').read_text(encoding='utf-8')
  index=(ROOT/'dashboard/index.html').read_text(encoding='utf-8')
  self.assertIn('Saara kaam 100/100 nahi hua',page)
  self.assertIn('🔒✅ LOCKED WORK',page);self.assertIn('⏳ PENDING WORK',page)
  self.assertIn('locked_work_ledger',server);self.assertIn('/lock-screen.html',server)
  self.assertIn('href="/lock-screen.html"',index)
 def test_no_universal_score_claim(self):
  ledger=json.loads((ROOT/'config/locked-work-ledger.json').read_text(encoding='utf-8'))
  self.assertIn('Saara kaam 100/100 nahi hua',ledger['score_truth'])
  self.assertTrue(all(x['state']!='100/100' for x in ledger['locked_work']))
if __name__=='__main__': unittest.main()
