#!/usr/bin/env python3
"""Build the active Selected-Version-B no-asset EP01 review surface."""
from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EPISODE = ROOT / "toonbaazi/production/episodes/tb-s01e01"
PLAN = EPISODE / "active-animatic-plan.json"
CUES = EPISODE / "active-dialogue-cues.json"
TIMING = EPISODE / "active-dialogue-timing.json"
OUTPUT = ROOT / "dashboard/animatic-review.html"

plan = json.loads(PLAN.read_text(encoding="utf-8"))
cues_doc = json.loads(CUES.read_text(encoding="utf-8"))
timing_doc = json.loads(TIMING.read_text(encoding="utf-8"))
for shot in plan["shots"]:
    shot["action"] = shot.get("description", shot.get("intent", ""))
    shot["framing"] = shot.get("intent", "active blueprint")
    shot["screen_text"] = []
timing = {row["cue_id"]: row for row in timing_doc["cues"]}
cues = {row["id"]: {"speaker": row["speaker"], "dialogue": row["dialogue"], "target_start": timing[row["id"]]["target_start"], "target_end": timing[row["id"]]["target_end"], "target_duration": timing[row["id"]]["target_duration"]} for row in cues_doc["cues"]}
payload = json.dumps({"plan": plan, "cues": cues}, ensure_ascii=False).replace("</", "<\\/")
plan_hash = hashlib.sha256(PLAN.read_bytes()).hexdigest()
timing_hash = hashlib.sha256(TIMING.read_bytes()).hexdigest()

page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="source-plan-sha256" content="{plan_hash}">
<meta name="dialogue-timing-sha256" content="{timing_hash}">
<title>TOONBAAZI EP01 Animatic Review</title>
<style>
:root{{--ink:#eee9dd;--muted:#a9a59b;--panel:#201f1c;--line:#3b3933;--gold:#dbb05a;--cyan:#55b9c7;--red:#d95858;--bg:#11110f}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,sans-serif}}header{{padding:20px clamp(16px,4vw,44px);border-bottom:1px solid var(--line);display:flex;gap:20px;justify-content:space-between;align-items:center;flex-wrap:wrap}}h1{{font-size:clamp(20px,3vw,32px);margin:0}}.truth{{color:var(--gold);font-weight:700}}main{{max-width:1320px;margin:auto;padding:24px;display:grid;grid-template-columns:minmax(0,1.5fr) minmax(300px,.7fr);gap:22px}}.stage,.panel{{background:var(--panel);border:1px solid var(--line);border-radius:14px}}.stage{{aspect-ratio:16/9;position:relative;overflow:hidden;padding:clamp(18px,4vw,52px);display:flex;flex-direction:column;justify-content:space-between;background:radial-gradient(circle at 75% 20%,#303a39,#191815 55%)}}.stamp{{position:absolute;right:18px;top:16px;border:2px solid var(--red);color:#ff8585;padding:7px 10px;transform:rotate(2deg);font-weight:800}}.shotid{{color:var(--cyan);font-weight:800;letter-spacing:.08em}}#action{{font-size:clamp(18px,2.2vw,30px);max-width:75%;font-weight:700}}#screen{{align-self:center;text-align:center;color:var(--gold);font-size:clamp(18px,2.4vw,34px);font-weight:900;text-shadow:0 2px 12px #000}}.lower{{display:flex;justify-content:space-between;gap:16px;color:var(--muted)}}.controls{{padding:16px;margin-top:12px;background:var(--panel);border:1px solid var(--line);border-radius:14px}}button,select{{background:#292822;color:var(--ink);border:1px solid #57534a;border-radius:8px;padding:9px 13px;font-weight:700}}button:hover{{border-color:var(--gold)}}input[type=range]{{width:100%;accent-color:var(--gold)}}.row{{display:flex;gap:10px;align-items:center;flex-wrap:wrap}}.time{{font-variant-numeric:tabular-nums;font-weight:800}}.panel{{padding:18px;max-height:75vh;overflow:auto}}.panel h2{{margin-top:0}}.cue{{padding:10px 0;border-bottom:1px solid var(--line)}}.cue b{{color:var(--cyan)}}.assets{{display:flex;flex-wrap:wrap;gap:6px}}.asset{{font-size:12px;border:1px solid var(--line);border-radius:999px;padding:4px 7px;color:var(--muted)}}.timeline{{display:flex;height:16px;margin:14px 0 6px;border-radius:999px;overflow:hidden;background:#292822}}.seg{{height:100%;border-right:1px solid #111;opacity:.65}}.seg.active{{opacity:1;outline:2px solid white;outline-offset:-2px}}.mobile{{margin-top:16px;padding:12px;border:1px dashed var(--line);width:min(100%,360px)}}.mobile strong{{color:var(--gold)}}@media(max-width:850px){{main{{grid-template-columns:1fr}}.panel{{max-height:none}}#action{{max-width:100%}}}}
</style></head>
<body>
<header><div><div class="truth">ANIMATIC BLUEPRINT · NOT FINAL · NOT FOR RELEASE</div><h1>TOONBAAZI EP01 — Pyaar, Wi-Fi aur Dhokha</h1></div><div>510 sec · 42 shots · 46 cues · 63 required assets</div></header>
<main><section><div class="stage"><div class="stamp">NO FINAL ART</div><div><div class="shotid" id="shotid"></div><div id="action"></div></div><div id="screen"></div><div class="lower"><span id="framing"></span><span id="range"></span></div></div><div class="controls"><div class="row"><button id="play">Play</button><button id="prev">Previous shot</button><button id="next">Next shot</button><label>Review speed <select id="speed"><option value="1">1x</option><option value="2">2x</option><option value="4" selected>4x</option><option value="8">8x</option></select></label><span class="time" id="clock"></span></div><input id="scrub" type="range" min="0" max="510" step="0.1" value="0"><div class="timeline" id="timeline"></div><div class="mobile"><strong>Mobile text check</strong><div id="mobiletext"></div></div></div></section><aside class="panel"><h2 id="scene"></h2><div id="cues"></div><h3>Required assets</h3><div class="assets" id="assets"></div><p class="truth">All listed assets remain uncreated and rights-unverified.</p></aside></main>
<script type="application/json" id="data">{payload}</script>
<script>
const data=JSON.parse(document.getElementById('data').textContent),shots=data.plan.shots,cues=data.cues;
let t=0,playing=false,last=0;const q=id=>document.getElementById(id);
const fmt=s=>`${{String(Math.floor(s/60)).padStart(2,'0')}}:${{String(Math.floor(s%60)).padStart(2,'0')}}`;
const shotAt=x=>shots.find(s=>x>=s.start&&x<s.end)||shots[shots.length-1];
function draw(){{const s=shotAt(t);q('shotid').textContent=`${{s.id}} · ${{s.scene}}`;q('scene').textContent=`${{s.scene}} review`;q('action').textContent=s.action;q('framing').textContent=s.framing;q('range').textContent=`${{fmt(s.start)}}–${{fmt(s.end)}}`;q('screen').innerHTML=s.screen_text.map(x=>`<div>${{escapeHtml(x)}}</div>`).join('');q('mobiletext').textContent=s.screen_text.join(' / ')||'No screen text in this shot.';q('cues').innerHTML=s.cues.map(id=>`<div class="cue"><b>${{id}} · ${{escapeHtml(cues[id].speaker)}} · ${{fmt(cues[id].target_start)}}–${{fmt(cues[id].target_end)}} (${{cues[id].target_duration.toFixed(1)}}s)</b><div>${{escapeHtml(cues[id].dialogue)}}</div></div>`).join('')||'<p>No dialogue cue; visual/action beat.</p>';q('assets').innerHTML=s.assets.map(x=>`<span class="asset">${{escapeHtml(x)}}</span>`).join('');q('clock').textContent=`${{fmt(t)}} / 08:30`;q('scrub').value=t;[...q('timeline').children].forEach((e,i)=>e.classList.toggle('active',shots[i].id===s.id));}}
function escapeHtml(x){{return String(x).replace(/[&<>\"]/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;'}}[c]))}}
shots.forEach((s,i)=>{{const e=document.createElement('div');e.className='seg';e.style.width=((s.end-s.start)/5.1)+'%';e.style.background=`hsl(${{35+i*9}},55%,45%)`;e.title=s.id;e.onclick=()=>{{t=s.start;draw()}};q('timeline').appendChild(e)}});
q('play').onclick=()=>{{playing=!playing;q('play').textContent=playing?'Pause':'Play';last=performance.now();requestAnimationFrame(tick)}};q('prev').onclick=()=>{{const s=shotAt(t),i=shots.indexOf(s);t=shots[Math.max(0,i-1)].start;draw()}};q('next').onclick=()=>{{const s=shotAt(t),i=shots.indexOf(s);t=shots[Math.min(shots.length-1,i+1)].start;draw()}};q('scrub').oninput=e=>{{t=Number(e.target.value);draw()}};
function tick(now){{if(!playing)return;t+=(now-last)/1000*Number(q('speed').value);last=now;if(t>=510){{t=510;playing=false;q('play').textContent='Play'}}draw();if(playing)requestAnimationFrame(tick)}}draw();
</script></body></html>"""
OUTPUT.write_text(page, encoding="utf-8")
print(f"wrote {OUTPUT.relative_to(ROOT)} from {PLAN.relative_to(ROOT)} sha256={plan_hash}")
