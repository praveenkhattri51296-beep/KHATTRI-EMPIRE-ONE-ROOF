import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.production_gate import evaluate

ROOT=Path(__file__).resolve().parents[1]


class ProductionGateTests(unittest.TestCase):
    def test_repository_without_receipts_is_pending_not_falsely_ready(self):
        report,failures=evaluate(ROOT)
        self.assertFalse(failures)
        self.assertEqual(report["overall"],"PENDING")
        self.assertFalse(report["release_ready"])
        self.assertEqual(report["counts"],{"verified":0,"pending":7,"blocked":0})
        self.assertFalse(any(report["boundaries"].values()))

    def test_complete_privacy_minimal_receipts_can_pass(self):
        contract=json.loads((ROOT/"toonbaazi/production/receipt-contract.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);contract_path=root/"toonbaazi/production/receipt-contract.json"
            contract_path.parent.mkdir(parents=True);contract_path.write_text(json.dumps(contract),encoding="utf-8")
            evidence=root/contract["evidence_directory"];evidence.mkdir(parents=True)
            rights_contract=root/"toonbaazi/production/rights-clearance-contract.json";rights_contract.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/"toonbaazi/production/rights-clearance-contract.json",rights_contract)
            originality_contract=root/"toonbaazi/production/originality-review-contract.json";shutil.copy2(ROOT/"toonbaazi/production/originality-review-contract.json",originality_contract)
            policy_contract=root/"toonbaazi/production/platform-policy-review-contract.json";shutil.copy2(ROOT/"toonbaazi/production/platform-policy-review-contract.json",policy_contract)
            table_contract=root/"toonbaazi/production/table-read-review-contract.json";shutil.copy2(ROOT/"toonbaazi/production/table-read-review-contract.json",table_contract)
            animatic_contract=root/"toonbaazi/production/animatic-qc-review-contract.json";shutil.copy2(ROOT/"toonbaazi/production/animatic-qc-review-contract.json",animatic_contract)
            selection=root/"toonbaazi/production/episodes/tb-s01e01/active-selection.json";selection.parent.mkdir(parents=True);shutil.copy2(ROOT/"toonbaazi/production/episodes/tb-s01e01/active-selection.json",selection)
            table_packet=root/"toonbaazi/production/episodes/tb-s01e01/active-table-read-packet.json";shutil.copy2(ROOT/"toonbaazi/production/episodes/tb-s01e01/active-table-read-packet.json",table_packet)
            animatic_plan=root/"toonbaazi/production/episodes/tb-s01e01/active-animatic-plan.json";shutil.copy2(ROOT/"toonbaazi/production/episodes/tb-s01e01/active-animatic-plan.json",animatic_plan)
            animatic_packet=root/"toonbaazi/production/episodes/tb-s01e01/active-animatic-retention-packet.json";shutil.copy2(ROOT/"toonbaazi/production/episodes/tb-s01e01/active-animatic-retention-packet.json",animatic_packet)
            for filename,spec in contract["receipts"].items():
                receipt={"schema":1,"episode":"tb-s01e01",**{key:True for key in spec["required_true"]}}
                (evidence/filename).write_text(json.dumps(receipt),encoding="utf-8")
            animatic=json.loads((evidence/"animatic-qc.json").read_text());ac=json.loads(animatic_contract.read_text());plan=json.loads(animatic_plan.read_text());render=evidence/"animatic/review.mp4";render.parent.mkdir();render.write_bytes(b"rendered animatic fixture");animatic.update({"candidate_sha256":json.loads(selection.read_text())["active_script_sha256"],"production_revision":4,"plan_sha256":hashlib.sha256(animatic_plan.read_bytes()).hexdigest(),"review_packet_sha256":hashlib.sha256(animatic_packet.read_bytes()).hexdigest(),"render_path":str(render.relative_to(root)).replace("\\","/"),"render_sha256":hashlib.sha256(render.read_bytes()).hexdigest(),"render_bytes":render.stat().st_size,"runtime_seconds":510,"mobile_viewport_width":360,"human_reviewer":{"watched_full_runtime":True,"role":"animatic_qc_reviewer","evidence_reference":"animatic-review-ref","device_class":"phone"},"review_passes":{key:"PASS" for key in ac["required_review_passes"]},"shot_results":[{"shot_id":shot["id"],"render_observed":True,"result":"PASS","mobile_legibility":"PASS","story_clarity":"PASS","pacing":"PASS","notes_reference":"note-"+shot["id"]} for shot in plan["shots"]],"dead_zone_ranges":[],"mobile_text_failures":[]});(evidence/"animatic-qc.json").write_text(json.dumps(animatic),encoding="utf-8")
            table=json.loads((evidence/"table-read.json").read_text());tc=json.loads(table_contract.read_text());packet=json.loads(table_packet.read_text());recording=evidence/"table-read/session.wav";recording.parent.mkdir();recording.write_bytes(b"consented full table read");table.update({"candidate_sha256":json.loads(selection.read_text())["active_script_sha256"],"production_revision":4,"packet_sha256":hashlib.sha256(table_packet.read_bytes()).hexdigest(),"session_recording_path":str(recording.relative_to(root)).replace("\\","/"),"session_recording_sha256":hashlib.sha256(recording.read_bytes()).hexdigest(),"session_recording_bytes":recording.stat().st_size,"speaker_consents":[{"speaker":speaker,"consent_verified":True,"scope":"internal_table_read","evidence_reference":"consent-"+speaker.lower()} for speaker in tc["required_speakers"]],"human_listener":{"listened_full_session":True,"role":"table_read_reviewer","evidence_reference":"listen-ref"},"cue_results":[{"cue_id":cue["id"],"result":"PASS","human_listened":True,"notes_reference":"note-"+cue["id"]} for scene in packet["scenes"] for cue in scene["cues"]],"revision_decision":"LOCK_CURRENT"});(evidence/"table-read.json").write_text(json.dumps(table),encoding="utf-8")
            originality=json.loads((evidence/"originality-review.json").read_text());originality.update({"candidate_sha256":json.loads(selection.read_text())["active_script_sha256"],"reviewer":{"human_independent":True,"is_owner":False,"is_author":False,"conflict_disclosed":True,"reviewer_role":"independent_originality_reviewer","evidence_reference":"owner-vault-review-ref"},"methods":{key:"PASS" for key in json.loads(originality_contract.read_text())["required_methods"]},"findings":[],"conclusion":"PASS"});(evidence/"originality-review.json").write_text(json.dumps(originality),encoding="utf-8")
            policy=json.loads((evidence/"platform-policy-review.json").read_text());pc=json.loads(policy_contract.read_text());policy.update({"candidate_sha256":json.loads(selection.read_text())["active_script_sha256"],"sources":[{"topic":topic,"url":"https://support.google.com/youtube/answer/"+str(1000+i),"title":topic,"checked_at":"2026-11-13T00:00:00Z","evidence_reference":"policy-ref-"+str(i)} for i,topic in enumerate(pc["required_source_topics"])],"assessments":{key:"PASS" for key in pc["required_assessments"]},"conflicts":[],"conclusion":"PASS"});(evidence/"platform-policy-review.json").write_text(json.dumps(policy),encoding="utf-8")
            categories=["script","visuals","voices","music","sfx","thumbnail"];assets=[];items=[]
            for category in categories:
                asset_id=category+"-01";asset_hash=hashlib.sha256(asset_id.encode()).hexdigest();assets.append({"asset_id":asset_id,"category":category,"sha256":asset_hash})
                basis={"script":"owner_original","visuals":"owner_original","voices":"performer_consent","music":"owner_original","sfx":"recorded_original","thumbnail":"owner_original"}[category]
                item={"asset_id":asset_id,"category":category,"sha256":asset_hash,"basis":basis,"evidence_reference":"vault-ref-"+category,"commercial_youtube":True,"intended_territory_covered":True,"derivative_use_allowed":True,"checked_at":"2026-11-13T00:00:00Z","verifier_role":"policy_rights_reviewer"}
                if category=="voices":item.update({"exact_take_id":"take-01","performer_or_model_identity_reference":"identity-ref","consent_or_model_license_reference":"consent-ref","reference_voice_consent_required":False,"reference_voice_consent_verified":False})
                items.append(item)
            inventory=evidence/"final-inventory.json";inventory.write_text(json.dumps({"assets":assets}),encoding="utf-8")
            rights=json.loads((evidence/"rights-clearance.json").read_text());rights.update({"candidate_sha256":json.loads(selection.read_text())["active_script_sha256"],"categories":{c:True for c in categories},"final_inventory_path":str(inventory.relative_to(root)).replace("\\","/"),"final_inventory_sha256":hashlib.sha256(inventory.read_bytes()).hexdigest(),"items":items})
            (evidence/"rights-clearance.json").write_text(json.dumps(rights),encoding="utf-8")
            report,failures=evaluate(root)
        self.assertFalse(failures)
        self.assertTrue(report["release_ready"])
        self.assertEqual(report["counts"]["verified"],7)

    def test_false_or_private_receipt_blocks(self):
        contract=json.loads((ROOT/"toonbaazi/production/receipt-contract.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);contract_path=root/"toonbaazi/production/receipt-contract.json"
            contract_path.parent.mkdir(parents=True);contract_path.write_text(json.dumps(contract),encoding="utf-8")
            evidence=root/contract["evidence_directory"];evidence.mkdir(parents=True)
            (evidence/"owner-approval.json").write_text(json.dumps({
                "schema":1,"episode":"tb-s01e01","story_approved":False,
                "final_render_approved":False,"publish_approved":False,"token":"forbidden"
            }),encoding="utf-8")
            report,failures=evaluate(root)
        self.assertTrue(failures)
        self.assertEqual(report["overall"],"BLOCKED")
        self.assertFalse(report["release_ready"])


if __name__=="__main__":unittest.main()
