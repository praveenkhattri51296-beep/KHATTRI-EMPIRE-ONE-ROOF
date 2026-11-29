#!/usr/bin/env python3
"""Verify the persistent owner operating-memory and dangerous-action lock."""
from __future__ import annotations
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
 sys.path.insert(0,str(ROOT))
from scripts.v1_release_evidence import _read as _read_bounded, _object as _strict_object
PATH=ROOT/"config/owner-operating-memory.json"
# Existing declared locks/actions; validation only, never an unlock authority.
EXPECTED_LOCK_STATES = {
 "repository_truth_authority": "LOCKED",
 "toonbaazi_identity": "LOCKED",
 "khattri_drive_vault": "LOCKED_DO_NOT_TOUCH",
 "dangerous_actions": "LOCKED_OWNER_PERMISSION_REQUIRED",
}
REQUIRED_DANGEROUS_ACTIONS = frozenset({
 "external publishing", "channel rename or deletion",
 "cloud move, rename, share, permission change, trash or permanent deletion",
 "protected-folder read or mutation", "credential, token or passphrase access",
 "OAuth/account authorization", "money, trading, deposit or financial action",
 "rights or consent self-approval", "owner approval impersonation",
})

def verify():
 try:
  return _verify()
 except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,OverflowError):
  # Malformed local input is a hold, never raw private data or an unlock.
  return {"ok":False,"release_ready":False,"failures":["invalid owner memory input"]}

def _verify():
 raw,_=_read_bounded(PATH.absolute(),256*1024)
 x=_strict_object(raw);fail=[]
 d=x.get("dangerous_action_lock",{});c=x.get("completion_lock_protocol",{});r=x.get("response_protocol",{})
 if d.get("status")!="PERMANENTLY_LOCKED_PENDING_EXPLICIT_OWNER_PERMISSION":fail.append("dangerous-action lock drift")
 if d.get("blanket_permission_invalid") is not True or d.get("background_unlock_forbidden") is not True:fail.append("unsafe blanket/background unlock")
 actions=d.get("actions")
 if (not isinstance(actions,list) or any(not isinstance(item,str) for item in actions)
     or len(actions)!=len(set(actions)) or not REQUIRED_DANGEROUS_ACTIONS.issubset(actions)):
  fail.append("dangerous action coverage incomplete")
 if c.get("silent_unlock_forbidden") is not True or c.get("automatic_unlock_forbidden") is not True or c.get("completed_work_stays_visible") is not True:fail.append("completion lock can disappear or unlock silently")
 if r.get("repeat_emoji")!="🔁" or r.get("number_pending_items") is not True:fail.append("repeat/numbered recap protocol drift")
 locks={}
 rows=x.get("permanent_locks")
 if not isinstance(rows,list):
  fail.append("ambiguous permanent lock entries");rows=[]
 for row in rows:
  identifier=row.get("id") if isinstance(row,dict) else None
  if not isinstance(identifier,str) or not identifier.strip() or identifier in locks:
   fail.append("ambiguous permanent lock identity");continue
  locks[identifier]=row.get("state")
 for lock_id,expected_state in EXPECTED_LOCK_STATES.items():
  if lock_id not in locks:fail.append("missing permanent lock: "+lock_id)
  elif locks[lock_id]!=expected_state:fail.append("permanent lock state drift: "+lock_id)
 pending=x.get("numbered_pending",[])
 if (not isinstance(pending,list) or any(not isinstance(row,dict) or type(row.get("number")) is not int for row in pending)
     or [row.get("number") for row in pending]!=list(range(1,len(pending)+1))):fail.append("pending list is not contiguous")
 chat=x.get("chat_ui_boundary",{})
 if chat.get("arena_chat_buttons_controlled_by_repository") is not False or chat.get("arena_chat_pinned_banner_guaranteed") is not False or chat.get("dashboard_permanent_lock_panel") is not True:fail.append("chat/dashboard UI boundary drift")
 presentation=x.get("chat_presentation_template",{})
 expected_order=["1-2 line seedha jawab ya status","3-5 short points, emoji ke saath","1 chhota sawaal ya agla kadam"]
 if presentation.get("status")!="PERMANENT_DEFAULT" or presentation.get("surface")!="Arena chat response text, not an image and not a screenshot" or presentation.get("order")!=expected_order:fail.append("permanent chat presentation drift")
 length=presentation.get("length_rule",{})
 if length.get("default_max_lines")!=10 or length.get("default_max_code_blocks")!=0 or length.get("long_form_requires_explicit_owner_request") is not True:fail.append("short-reply length rule drift")
 ch2=x.get("recall_triggers",{}).get("CH2",{})
 if ch2.get("state")!="PERMANENT_CURRENT_PROJECT_RECALL_LOCKED" or ch2.get("silent_removal_forbidden") is not True or ch2.get("automatic_unlock_forbidden") is not True or ch2.get("presentation_mutation_authorized") is not False or "active parent-project subproject" not in ch2.get("meaning","") or "active internal subproject label" not in ch2.get("identity_boundary","") or "public channel identity remains Toonbaazi" not in ch2.get("identity_boundary","") or "TOONBAAZI ULTIMATE EXTREME GOD TIER" not in ch2.get("identity_boundary",""):fail.append("CH2 current-project hierarchy drift")
 ultimate=x.get("recall_triggers",{}).get("ULTIMATE",{})
 if ultimate.get("state")!="PERMANENT_PARENT_PROJECT_RECALL_LOCKED" or ultimate.get("silent_removal_forbidden") is not True or ultimate.get("automatic_unlock_forbidden") is not True or "CH1 Unfortunately Human" not in ultimate.get("meaning","") or "backend" not in ultimate.get("meaning","") or not (ROOT/"config/ultimate-master-workboard.json").is_file():fail.append("ULTIMATE parent recall drift")
 vault=x.get("cloud_vault_request",{})
 if vault.get("contents_read") is not False or vault.get("mutation_performed") is not True or vault.get("current_action")!="OWNER_AUTHORIZED_BACKUP_COMPLETED_RELOCKED" or vault.get("future_mutation_authorized") is not False or not (ROOT/vault.get("receipt","")).is_file():fail.append("protected cloud vault receipt/relock drift")
 state=x.get("current_state",{})
 if state.get("release_ready") is not False or state.get("freeze")!="OPEN":fail.append("pending EP01 mislabeled final")
 return {"ok":not fail,"name":x.get("name"),"goal":x.get("owner_goal"),"dangerous_actions":d.get("status"),"permanent_locks":len(locks),"repeat_emoji":r.get("repeat_emoji"),"current_stage":state.get("current_pipeline_stage"),"pending_items":len(pending),"release_ready":state.get("release_ready"),"failures":fail}

def main():
 p=argparse.ArgumentParser();p.add_argument("--verify",action="store_true");a=p.parse_args()
 if not a.verify:p.error("use --verify")
 report=verify();print(json.dumps(report,indent=2,ensure_ascii=False));return 0 if report["ok"] else 1
if __name__=="__main__":raise SystemExit(main())
