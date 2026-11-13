import hashlib,json,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];EP=ROOT/'toonbaazi/production/episodes/tb-s01e01';SCRIPT=EP/'ultimate-battle/version-b-event-level.md'
class EP01Revision4Closures(unittest.TestCase):
 def test_identified_page_weaknesses_are_closed_without_final_claim(self):
  s=SCRIPT.read_text()
  for marker in ('PRODUCTION REVISION 4','Chai Circuit','fictional North-Indian college lane','local-session doorway','No hidden microphone','damp exam-prep chit','ROUND TWO REQUIRES A CHIT — THE ONE FROM TABLE 7'):
   self.assertIn(marker,s)
  self.assertNotIn('DilSe Café',s);self.assertNotIn('claims final',s.lower())
 def test_all_active_receipts_follow_exact_revision4_hash(self):
  digest=hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
  for name,key in [('active-selection.json','active_script_sha256'),('ep01-exact-page-score.json','candidate_sha256'),('pre-voice-readiness.json','candidate_sha256'),('voice-casting-lock.json','candidate_sha256'),('active-table-read-packet.json','candidate_sha256'),('active-animatic-retention-packet.json','candidate_sha256')]:
   self.assertEqual(json.loads((EP/name).read_text())[key],digest,name)
 def test_page_improvement_remains_evidence_capped(self):
  x=json.loads((EP/'ep01-exact-page-score.json').read_text());cards={r['scorecard_id']:r for r in x['scorecards']}
  self.assertEqual(cards['script_100']['raw_score'],93);self.assertEqual(cards['script_100']['reported_score'],84)
  self.assertEqual(cards['dialogue_comedy_language_100']['reported_score'],84)
  self.assertFalse(x['quality_proven']);self.assertFalse(x['release_ready']);self.assertFalse(x['owner_approved'])
if __name__=='__main__':unittest.main()
