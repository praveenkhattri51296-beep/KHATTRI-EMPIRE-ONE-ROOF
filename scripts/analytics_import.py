#!/usr/bin/env python3
"""Import an owner-authorized YouTube Analytics CSV export without network access."""
from __future__ import annotations
import argparse,csv,json,os
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ALIASES={"video id":"video_id","video_id":"video_id","title":"title","impressions click-through rate (%)":"ctr","ctr":"ctr","average percentage viewed (%)":"avg_view_percentage","avg_view_percentage":"avg_view_percentage","returning viewers":"returning_viewers","returning_viewers":"returning_viewers","slug":"slug","published at":"published_at","published_at":"published_at","impressions":"impressions"}

def number(value,percent=False):
    if value is None or not str(value).strip():return None
    text=str(value).strip().replace(',','').replace('%',''); n=float(text)
    if percent and not 0<=n<=100:raise ValueError('percentage outside 0..100')
    return n

def main(argv=None):
    ap=argparse.ArgumentParser();ap.add_argument('csv_file');a=ap.parse_args(argv)
    source=Path(a.csv_file).resolve()
    if not source.is_file():raise SystemExit('CSV not found')
    rows=[]
    with source.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        for raw in reader:
            normalized={ALIASES.get(k.strip().lower(),k.strip().lower()):v for k,v in raw.items() if k}
            vid=(normalized.get('video_id') or '').strip()
            if not vid:continue
            rows.append({'video_id':vid,'slug':(normalized.get('slug') or '').strip() or None,
                         'title':(normalized.get('title') or '')[:100],
                         'published_at':(normalized.get('published_at') or '').strip() or None,
                         'impressions':int(number(normalized.get('impressions')) or 0),
                         'ctr':number(normalized.get('ctr'),True),
                         'avg_view_percentage':number(normalized.get('avg_view_percentage'),True),
                         'returning_viewers':int(number(normalized.get('returning_viewers')) or 0)})
    output=ROOT/'state/analytics.json';tmp=output.with_suffix('.tmp');tmp.write_text(json.dumps({'source':source.name,'videos':rows},indent=2),encoding='utf-8');os.replace(tmp,output)
    print(json.dumps({'imported':len(rows),'output':str(output.relative_to(ROOT))}));return 0
if __name__=='__main__':raise SystemExit(main())
