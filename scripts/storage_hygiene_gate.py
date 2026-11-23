#!/usr/bin/env python3
"""Detect exact reproducible cache residue without deleting protected data."""
from __future__ import annotations
import json,os,sys
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def evaluate(root:Path=ROOT)->tuple[dict,list[str]]:
 contract=json.loads((root/'config/storage-hygiene-contract.json').read_text(encoding='utf-8'));fail=[];ignored=set(contract['ignored_roots']);dirs=set(contract['forbidden_directory_names']);suffixes=tuple(contract['forbidden_file_suffixes']);names=set(contract['forbidden_exact_filenames']);counts={'cache_directories':0,'cache_files':0,'symlink_residue':0}
 if contract.get('ignored_roots') != ['.git','.venv']:fail.append('storage ignored-root boundary drift')
 for current,dirnames,filenames in os.walk(root,topdown=True,followlinks=False):
  base=Path(current);dirnames[:]=[name for name in dirnames if not (base==root and name in ignored)]
  for name in list(dirnames):
   path=base/name
   if name in dirs:
    counts['cache_directories']+=1
    if path.is_symlink():counts['symlink_residue']+=1
    dirnames.remove(name)
  for name in filenames:
   path=base/name
   if name in names or name.endswith(suffixes):
    counts['cache_files']+=1
    if path.is_symlink():counts['symlink_residue']+=1
 automation=contract.get('automation',{})
 if automation!={'python_bytecode_prevention':True,'scheduled_residue_detection':True,'automatic_file_deletion':False,'automatic_directory_deletion':False}:fail.append('storage automation boundary drift')
 if any(value is not False for value in contract.get('boundaries',{}).values()):fail.append('protected storage boundary drift')
 residue=sum(counts.values())-counts['symlink_residue']
 if residue:fail.append('reproducible cache residue detected')
 report={'version':1,'generated_at_utc':datetime.now(timezone.utc).isoformat(),'ok':not fail,'state':'CLEAN' if not fail else 'ATTENTION_REPRODUCIBLE_RESIDUE','counts':counts,'residue_items':residue,'paths_disclosed':False,'automatic_deletion_performed':False,'protected_data_touched':False,'failures':fail,'truth':'This gate detects exact reproducible cache residue only. It neither deletes residue nor touches databases, reports, evidence, backups, archives, source or ambiguous files.'}
 return report,fail
def main():
 report,fail=evaluate();print(json.dumps(report,indent=2,ensure_ascii=False));return 1 if fail else 0
if __name__=='__main__':sys.exit(main())
