import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];P=ROOT/'toonbaazi/production/episodes/tb-s01e01/step-by-step-master-status.md'
class StepByStepMasterStatusTests(unittest.TestCase):
 def test_scores_are_separated_and_honest(self):
  s=P.read_text()
  for marker in ('Arena editorial raw','Evidence score','Team execution','93/100','84/100 capped','100/100 scoped','Team execution:** `NULL`'):
   self.assertIn(marker,s)
  self.assertIn('No other layer is currently allowed to inherit those 100s.',s)
 def test_script_locations_and_pending_chain_exist(self):
  s=P.read_text();self.assertIn('version-b-event-level.md',s);self.assertIn('scripts/build_ep01_active_package.py',s)
  for n in range(1,14):self.assertIn(f'{n}. ',s)
 def test_exact_revision4_hash_is_named(self):
  self.assertIn('b38f5d38bb8c659ac361696f53e3569b47cae94f8adef643ae8cea5a6bfe5afd',P.read_text())
if __name__=='__main__':unittest.main()
