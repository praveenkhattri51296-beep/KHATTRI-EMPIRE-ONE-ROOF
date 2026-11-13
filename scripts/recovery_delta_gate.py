#!/usr/bin/env python3
"""Measure committed drift after the locked backup without reading protected cloud data."""
from __future__ import annotations
import hashlib,json,re,subprocess,sys
from datetime import datetime,timezone
from pathlib import Path
from typing import Any
ROOT=Path(__file__).resolve().parents[1];GIT_SHA=re.compile(r'^[a-f0-9]{40}$')
def load(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def git(root:Path,*args:str)->subprocess.CompletedProcess[str]:return subprocess.run(['git',*args],cwd=root,text=True,capture_output=True)
def evaluate(root:Path=ROOT)->tuple[dict[str,Any],list[str]]:
 contract=load(root/'config/recovery-delta-contract.json');receipt=load(root/contract['backup_receipt']);fail=[];source=contract.get('expected_source_commit');head_run=git(root,'rev-parse','HEAD');head=head_run.stdout.strip()
 if receipt.get('source_commit')!=source or GIT_SHA.fullmatch(str(source)) is None:fail.append('delta source does not match locked backup receipt')
 if head_run.returncode or GIT_SHA.fullmatch(head) is None:fail.append('current Git HEAD is unavailable')
 source_ok=git(root,'cat-file','-e',f'{source}^{{commit}}').returncode==0
 if not source_ok:fail.append('locked backup commit is unavailable in repository history')
 ancestor=source_ok and bool(head) and git(root,'merge-base','--is-ancestor',source,head).returncode==0
 if not ancestor:fail.append('locked backup commit is not an ancestor of current HEAD')
 ahead=0;records=[];counts={key:0 for key in contract.get('required_statuses',[])}
 if ancestor:
  count_run=git(root,'rev-list','--count',f'{source}..{head}');ahead=int(count_run.stdout.strip()) if count_run.returncode==0 and count_run.stdout.strip().isdigit() else -1
  if ahead<0:fail.append('commit delta count is unavailable')
  diff=git(root,'diff','--name-status','--find-renames',source,head)
  if diff.returncode:fail.append('committed path delta is unavailable')
  else:
   for raw in diff.stdout.splitlines():
    parts=raw.split('\t');status=parts[0][:1]
    if status not in counts or len(parts)<2:fail.append('unexpected Git delta status');continue
    counts[status]+=1;path=parts[-1];blob=git(root,'rev-parse',f'{head}:{path}') if status!='D' else git(root,'rev-parse',f'{source}:{path}')
    digest=blob.stdout.strip() if blob.returncode==0 else '0'*40;records.append(f'{status}\t{path}\t{digest}')
 policy=contract.get('report_policy',{});privacy_ok=policy=={'include_repository_paths':False,'include_file_contents':False,'include_credentials':False,'include_only_counts_and_delta_digest':True}
 if not privacy_ok:fail.append('delta report privacy policy drift')
 boundaries=contract.get('boundaries',{})
 if not boundaries or any(value is not False for value in boundaries.values()):fail.append('recovery delta mutation or overclaim boundary drift')
 threshold=contract.get('owner_attention_threshold_commits')
 if not isinstance(threshold,int) or threshold<1:fail.append('owner attention threshold is invalid');threshold=0
 current=bool(head and source==head);attention=not current and ahead>=threshold if ahead>=0 else False;ok=not fail
 report={'version':1,'generated_at_utc':datetime.now(timezone.utc).isoformat(),'ok':ok,'state':'BLOCKED' if fail else 'CURRENT' if current else 'ATTENTION_BACKUP_REFRESH_OWNER_GATED' if attention else 'DELTA_TRACKED','source_commit':source,'current_head':head if GIT_SHA.fullmatch(head or '') else None,'backup_commit_is_current':current,'source_is_ancestor':ancestor,'commits_after_backup':ahead,'changed_tracked_paths':len(records),'status_counts':{key:value for key,value in counts.items() if value},'delta_manifest_sha256':hashlib.sha256(('\n'.join(sorted(records))+'\n').encode()).hexdigest(),'paths_or_contents_disclosed':False,'protected_drive_read':False,'cloud_mutation':False,'backup_refresh_performed':False,'full_disaster_recovery_proven':False,'owner_attention_required':attention,'failures':fail,'truth':'The digest accounts for committed Git drift after the locked backup. It neither reads the protected Drive folder nor refreshes the backup; current full disaster recovery remains unproven.'}
 return report,fail
def main():
 report,fail=evaluate();print(json.dumps(report,indent=2,ensure_ascii=False));return 1 if fail else 0
if __name__=='__main__':sys.exit(main())
