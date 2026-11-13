import json,subprocess,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];CONFIG=ROOT/'config/safe-improvement-queue.json';REPORT=ROOT/'reports/safe-improvement-queue.json'
class SafeImprovementRunnerTests(unittest.TestCase):
 def test_queue_is_bounded_ordered_and_non_mutating(self):
  x=json.loads(CONFIG.read_text());self.assertEqual(len(x['tasks']),40);self.assertEqual([r['order'] for r in x['tasks']],list(range(1,41)));self.assertEqual(x['limits']['retries_per_task'],0);self.assertLessEqual(x['limits']['maximum_total_seconds'],240);self.assertTrue(all(v is False for v in x['boundaries'].values()))
 def test_dry_run_validates_allowlist(self):
  r=subprocess.run(['python3',str(ROOT/'scripts/safe_improvement_runner.py'),'--dry-run'],cwd=ROOT,capture_output=True,text=True);self.assertEqual(r.returncode,0,r.stdout+r.stderr);x=json.loads(r.stdout);self.assertTrue(x['ok']);self.assertEqual(x['tasks'],40);self.assertEqual(x['retries'],0)
 def test_recorded_full_run_has_named_scope(self):
  x=json.loads(REPORT.read_text());self.assertEqual(x['score_name'],'safe queue run score');self.assertEqual(x['run_score'],100);self.assertEqual(x['tasks_passed'],40);self.assertTrue(x['ok']);self.assertIn('not creative quality',x['score_scope'])
if __name__=='__main__':unittest.main()
