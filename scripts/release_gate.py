#!/usr/bin/env python3
"""Fail-closed production release gate. It never uploads anything."""
from __future__ import annotations
import argparse, json, os, sys
from datetime import datetime, timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def load(path,default):
    try:return json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):return default

def main(argv=None):
    ap=argparse.ArgumentParser(); ap.add_argument('--slug'); a=ap.parse_args(argv)
    config=load(ROOT/'config/control-plane.json',{})
    if not config.get('autonomy',{}).get('external_publish',False):
        print('BLOCKED: external_publish is false'); return 2
    if os.environ.get('ENABLE_PRODUCTION_PUBLISH')!='I_UNDERSTAND_AND_ENABLE':
        print('BLOCKED: explicit production environment lock is absent'); return 2
    rights=load(ROOT/'state/rights-manifest.json',{}).get('items',{})
    quality=load(ROOT/'reports/quality.json',{}).get('jobs',[])
    candidates=[x for x in quality if x.get('ready_to_publish') and (not a.slug or x.get('slug')==a.slug)]
    candidates=[x for x in candidates if rights.get(x['slug'],{}).get('approved')]
    if not candidates:
        print('BLOCKED: no rights-approved, rendered, QC-passing candidate'); return 2
    print(json.dumps({'gate':'PASS','at':datetime.now(timezone.utc).isoformat(),'candidates':[x['slug'] for x in candidates]}))
    return 0
if __name__=='__main__': raise SystemExit(main())
