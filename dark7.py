#!/usr/bin/env python3
"""Deterministic CH1 renderer compatibility entry point.

Uses official/local executables only. It never overwrites a completed render unless
--force is supplied and keeps temporary material outside the final output name.
"""
from __future__ import annotations
import argparse, json, math, os, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
BANK=ROOT/'channel1-dark-v3/scripts-bank.json'; ART=ROOT/'channel1-dark-v3/art'; OUT=ROOT/'channel1-dark-v3/output'

def job_for(slug):
    data=json.loads(BANK.read_text(encoding='utf-8'))
    for job in data.get('jobs',[]):
        if job.get('slug')==slug:return job
    raise SystemExit(f'unknown slug: {slug}')

def narration(job):
    parts=[job.get('hook_say','')]+[p.get('say','') for p in job.get('points',[])]+[job.get('outro_say','')]
    return ' '.join(x.strip() for x in parts if x and x.strip())

def command_for(slug,work):
    job=job_for(slug); text=narration(job)
    if not text: raise SystemExit('job has no narration')
    edge=shutil.which('edge-tts'); ffmpeg=shutil.which('ffmpeg'); ffprobe=shutil.which('ffprobe')
    if not edge or not ffmpeg or not ffprobe: raise SystemExit('requires edge-tts, ffmpeg and ffprobe')
    audio=work/'voice.mp3'
    subprocess.run([edge,'--voice','en-US-GuyNeural','--rate','+4%','--text',text,'--write-media',str(audio)],check=True,timeout=300)
    probe=subprocess.run([ffprobe,'-v','error','-show_entries','format=duration','-of','default=nw=1:nk=1',str(audio)],capture_output=True,text=True,check=True)
    duration=max(5.0,float(probe.stdout.strip())); short=job.get('kind')=='short' or duration<=60
    width,height=(1080,1920) if short else (1920,1080)
    images=sorted(ART.glob('*.jpg'))+sorted(ART.glob('*.png'))
    if not images: raise SystemExit('no art assets')
    count=min(len(images),max(1,math.ceil(duration/7))); segment=duration/count
    cmd=[ffmpeg,'-y']
    for image in images[:count]: cmd += ['-loop','1','-t',f'{segment:.3f}','-i',str(image)]
    cmd += ['-i',str(audio)]
    filters=[]
    for i in range(count):
        filters.append(f'[{i}:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},fps=30,format=yuv420p[v{i}]')
    filters.append(''.join(f'[v{i}]' for i in range(count))+f'concat=n={count}:v=1:a=0[v]')
    final=OUT/f'{slug}.mp4'; tmp=work/'render.mp4'
    cmd += ['-filter_complex',';'.join(filters),'-map','[v]','-map',f'{count}:a:0','-c:v','libx264','-preset','medium','-crf','20','-c:a','aac','-b:a','192k','-shortest','-movflags','+faststart',str(tmp)]
    return cmd,tmp,final

def main(argv=None):
    ap=argparse.ArgumentParser(); ap.add_argument('slug'); ap.add_argument('--force',action='store_true'); ap.add_argument('--dry-run',action='store_true'); a=ap.parse_args(argv)
    job=job_for(a.slug); final=OUT/f'{a.slug}.mp4'
    if final.exists() and final.stat().st_size>500_000 and not a.force:
        print(f'SKIP completed: {final}'); return 0
    if a.dry_run:
        print(json.dumps({'slug':a.slug,'title':job.get('title'),'narration_chars':len(narration(job)),'output':str(final.relative_to(ROOT))})); return 0
    OUT.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='render-',dir=str(OUT)) as td:
        cmd,tmp,destination=command_for(a.slug,Path(td)); subprocess.run(cmd,check=True,timeout=7200)
        if tmp.stat().st_size<500_000: raise SystemExit('render failed size gate')
        os.replace(tmp,destination)
    print(f'RENDERED {destination.relative_to(ROOT)} {destination.stat().st_size} bytes'); return 0
if __name__=='__main__': raise SystemExit(main())
