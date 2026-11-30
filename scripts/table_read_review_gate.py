#!/usr/bin/env python3
"""Validate consented, recorded and human-listened exact-candidate table-read evidence."""
from __future__ import annotations
import hashlib,json,re,sys
from datetime import datetime,timezone
from pathlib import Path
from typing import Any
ROOT=Path(__file__).resolve().parents[1];SHA=re.compile(r'^[a-f0-9]{64}$')
try:
 from scripts.rights_clearance_gate import load as _load_evidence, forbidden_keys as _forbidden_keys
except ModuleNotFoundError:  # direct script execution
 from rights_clearance_gate import load as _load_evidence, forbidden_keys as _forbidden_keys
def load(path):return _load_evidence(Path(path))
def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def forbidden(value:Any,names:set[str])->set[str]:
 return _forbidden_keys(value,names)
def evaluate(root:Path=ROOT)->tuple[dict,list[str]]:
 contract=load(root/'toonbaazi/production/table-read-review-contract.json');selection=load(root/contract['candidate_source']);packet_path=root/contract['packet_path'];packet=load(packet_path);path=root/contract['receipt_path'];fail=[];base={'version':1,'generated_at':datetime.now(timezone.utc).isoformat(),'episode':contract['episode'],'candidate_sha256':selection['active_script_sha256'],'table_read_passed':False,'publish_authorized':False,'final_voice_quality_proven':False}
 try:path.lstat()
 except FileNotFoundError:return {**base,'ok':True,'state':'PENDING_RECORDED_HUMAN_TABLE_READ','present':False,'failures':[],'truth':'The exact-candidate table-read intake is ready, but no consented recording and human-listened receipt exists. Missing evidence remains pending.'},[]
 except OSError:
  fail.append('receipt presence is unconfirmed');return {**base,'ok':False,'state':'BLOCKED','present':None,'failures':fail},fail
 try:r=load(path)
 except (OSError,ValueError):
  fail.append('table-read receipt is invalid JSON');return {**base,'ok':False,'state':'BLOCKED','present':True,'failures':fail},fail
 if type(r.get('schema')) is not int or r.get('schema')!=1 or r.get('episode')!=contract['episode'] or r.get('candidate_sha256')!=selection['active_script_sha256'] or r.get('production_revision')!=selection['production_revision']:fail.append('schema, episode or exact Revision 4 binding mismatch')
 if r.get('packet_sha256')!=digest(packet_path) or packet.get('cue_count')!=contract['required_cue_count']:fail.append('exact table-read packet hash or cue count mismatch')
 for field in contract['required_true']:
  if r.get(field) is not True:fail.append(f'required table-read evidence is not true: {field}')
 rel=r.get('session_recording_path');prefix=contract['recording_path_prefix'];recording=root/rel if isinstance(rel,str) and rel.startswith(prefix) and '..' not in Path(rel).parts else root/'__missing__'
 if not recording.is_file() or not SHA.fullmatch(str(r.get('session_recording_sha256',''))) or (recording.is_file() and digest(recording)!=r.get('session_recording_sha256')) or (recording.is_file() and recording.stat().st_size!=r.get('session_recording_bytes')):fail.append('session recording path, hash or byte count mismatch')
 consents=r.get('speaker_consents',[]);required=set(contract['required_speakers']);speakers={row.get('speaker') for row in consents if isinstance(row,dict)}
 if speakers!=required or len(consents)!=len(required) or any(row.get('consent_verified') is not True or row.get('scope')!='internal_table_read' or not isinstance(row.get('evidence_reference'),str) or not row.get('evidence_reference') for row in consents if isinstance(row,dict)):fail.append('speaker consent coverage is incomplete')
 listener=r.get('human_listener',{})
 if listener.get('listened_full_session') is not True or not all(isinstance(listener.get(key),str) and listener.get(key) for key in ('role','evidence_reference')):fail.append('human listener evidence is incomplete')
 expected=[cue['id'] for scene in packet['scenes'] for cue in scene['cues']];results=r.get('cue_results',[]);ids=[row.get('cue_id') for row in results if isinstance(row,dict)]
 if ids!=expected or len(results)!=contract['required_cue_count']:fail.append('47 ordered cue results do not match exact packet')
 if any(row.get('result')!='PASS' or row.get('human_listened') is not True or not isinstance(row.get('notes_reference'),str) or not row.get('notes_reference') for row in results if isinstance(row,dict)):fail.append('every exact cue must have human-listened PASS evidence')
 if r.get('revision_decision')!='LOCK_CURRENT':fail.append('revision decision does not lock the exact current candidate')
 hits=forbidden(r,set(contract['privacy_forbidden_fields']))
 if hits:fail.append('forbidden private fields present: '+','.join(sorted(hits)))
 if any(value is not False for value in contract['boundaries'].values()):fail.append('table-read boundary drift')
 ok=not fail
 return {**base,'ok':ok,'state':'VERIFIED' if ok else 'BLOCKED','present':True,'table_read_passed':ok,'cue_results_verified':len(results) if ok else 0,'speaker_consents_verified':len(consents) if ok else 0,'failures':fail,'truth':'VERIFIED proves only the consented exact-candidate recorded table read and named human listening review. It does not prove final voice quality, rights clearance, owner approval or publishing authority.'},fail
def main():
 report,fail=evaluate();print(json.dumps(report,indent=2,ensure_ascii=False));return 1 if fail else 0
if __name__=='__main__':sys.exit(main())
