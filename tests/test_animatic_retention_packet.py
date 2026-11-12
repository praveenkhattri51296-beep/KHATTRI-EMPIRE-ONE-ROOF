import hashlib,json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];EP=ROOT/'toonbaazi/production/episodes/tb-s01e01'
class AnimaticRetentionPacketTests(unittest.TestCase):
 def test_packet_exact_and_fail_closed(self):
  r=subprocess.run(['python3',str(ROOT/'scripts/build_animatic_retention_packet.py')],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(r.returncode,0,r.stdout+r.stderr);o=json.loads(r.stdout);p=json.loads((EP/'active-animatic-retention-packet.json').read_text())
  self.assertEqual(o['shots'],42);self.assertEqual(p['plan_sha256'],hashlib.sha256((EP/'active-animatic-plan.json').read_bytes()).hexdigest())
  self.assertEqual(len(p['review_passes']),5);self.assertTrue(all(x['result'] is None for x in p['review_passes']))
  self.assertTrue(all(v is False for v in p['boundaries'].values()))
  self.assertTrue(all(x['render_observed'] is False and x['pacing'] is None for x in p['shots']))
 def test_dashboard_truth_boundary(self):
  page=(ROOT/'dashboard/retention-review.html').read_text();index=(ROOT/'dashboard/index.html').read_text()
  self.assertIn('Packet ready ≠ retention proven',page);self.assertIn('NO RETENTION CLAIM',page)
  self.assertIn('href="/retention-review.html"',index)
if __name__=='__main__':unittest.main()
