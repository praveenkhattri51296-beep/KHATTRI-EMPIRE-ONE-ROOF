#!/usr/bin/env python3
"""Build production revision 4 for the selected EP01 Version B script.

The selected Version B path is the one canonical active script. V1 and Version
A remain rollback/comparison evidence. Revision 4 claims no performance, art,
rights, final approval, audience response, or release state.
"""
from __future__ import annotations
import hashlib,json,re,textwrap
from collections import Counter,defaultdict
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
EP=ROOT/"toonbaazi/production/episodes/tb-s01e01"
SCRIPT=EP/"ultimate-battle/version-b-event-level.md"
SCENE_RE=re.compile(r"^## (S\d{2}) — (.+?) \((\d+):(\d+)–(\d+):(\d+)\)$")
BOLD=re.compile(r"^\*\*(.+?)\*\*$")
SPEAKER=re.compile(r"^(KHATTRI|ROCKY|GOLU|STAFF|PROFESSOR)(?:\s*\((.+)\))?$",re.I)

SCENE_META={
"S01":("cold_open_contradiction","Chai Circuit blackout","Why must the room choose a secret?","romantic comedy becomes a public moral threat",["thirty-phone reveal","trio threat reaction","Khattri deadline/title"],["BG_CAFE_MONSOON_BLACKOUT","CHAR_TRIO_NIGHT","PROP_PHONE_SYSTEM","PROP_PUBLIC_BOARD_V2","FX_LIGHTNING_BROKEN_BARS"]),
"S02":("character_desire","Chai Circuit beside fictional North-Indian college lane","Why does being named matter to Golu?","Golu's need to be noticed becomes emotionally legible",["warm cafe reset","trio signal banter","Table 7 network and planted-chit reveal"],["BG_CAFE_WARM_WIDE","CHAR_TRIO_CAFE_V2","PROP_GOLU_PHONE_V2","PROP_TABLE7_RAINCOAT"]),
"S03":("inciting_mistake","Table 7","Will Golu trade privacy for recognition?","one true answer gives the trap emotional leverage",["question insert","Rocky/Golu answer","empty-raincoat and planted-chit reveal"],["BG_TABLE7_V2","CHAR_GOLU_CLOSE_V2","CHAR_ROCKY_CAFE_V2","CHAR_KHATTRI_CAFE_V2","PROP_PHONE_QUESTION_UI","PROP_EMPTY_RAINCOAT"]),
"S04":("escalation_1","Chai Circuit floor","What is the system rewarding?","the trio performs and Khattri discovers reaction dependence",["three prompts","performance chaos","saucer counter experiment"],["BG_CAFE_PERFORMANCE","CHAR_TRIO_PERFORMANCE","PROP_COUNTER_UI","PROP_CHAI_SAUCER","FX_REACTION_COUNTER"]),
"S05":("escalation_2","Chai Circuit shutter","How far will the room perform?","monsoon traps the crowd and personalised challenges spread",["shutter/rain escalation","challenge montage","Khattri submission-and-reaction discovery"],["BG_CAFE_SHUTTER_RAIN","CHAR_CROWD_CAFE","PROP_CHALLENGE_UI","FX_MONSOON_WINDOWS"]),
"S06":("relationship_cost","Chai Circuit vote floor","Will the trio believe the frame against Khattri?","public certainty turns Khattri into the convenient villain",["false evidence reveal","trio trust fracture","82-percent vote"],["BG_CAFE_VOTE","CHAR_TRIO_CONFLICT","PROP_VOTE_UI","PROP_BILL_PHOTO_EVIDENCE"]),
"S07":("midpoint_reversal","Chai Circuit tables","Was Golu ever uniquely chosen?","the same romance script is exposed across the room",["table-message comparison","Golu realization","exposure-choice blackout"],["BG_CAFE_TABLE_MONTAGE","CHAR_GOLU_HURT_V2","PROP_MULTI_PHONE_MESSAGES","FX_EMERGENCY_BOARD"]),
"S08":("escalation_3","Chai Circuit portrait board","Will Golu sacrifice Khattri for validation?","Rocky protects Khattri and Golu rejects the private deal",["portrait vote","Rocky shield","Golu locks phone"],["BG_CAFE_PORTRAIT_BOARD","CHAR_ROCKY_PROTECT","CHAR_KHATTRI_COMPOSED","CHAR_GOLU_CHOICE","PROP_PRIVATE_DEAL_UI"]),
"S09":("emotional_reversal","Chai Circuit quiet pocket","Why did Golu continue after doubt?","Golu admits attention need and Rocky stops a reflex joke",["question-four evidence","Golu confession","stopped-joke apology"],["BG_CAFE_QUIET_RAIN","CHAR_GOLU_CONFESSION","CHAR_ROCKY_SOFTEN","CHAR_KHATTRI_HURT"]),
"S10":("solution_discovery","Chai Circuit reaction floor","What actually powers the system?","Khattri identifies reaction as the fuel and proposes script refusal",["reaction observation","human-pattern deduction","phones-face-down start"],["BG_CAFE_REACTION_MAP","CHAR_KHATTRI_DEDUCTION","PROP_REACTION_BOARD","PROP_PHONE_FACE_DOWN"]),
"S11":("earned_payoff","Table 7 and cafe floor","Can honest truths deny the trap its weapon?","Golu, Rocky and Khattri choose accountable truth together",["Golu addresses room","Rocky truth","Khattri truth/trio unity"],["BG_CAFE_PUBLIC_CLIMAX","CHAR_GOLU_TABLE7","CHAR_ROCKY_CONFESSION","CHAR_KHATTRI_CONFESSION","PROP_TRIPLE_RECEIPT"]),
"S12":("false_resolution_broken","Chai Circuit system board","Will the crowd stop feeding the panic?","the entire room turns phones down and the system dies",["system lie barrage","crowd face-down wave","board death/rain silence"],["BG_CAFE_SYSTEM_PANIC","CHAR_CROWD_PHONES_DOWN","PROP_PANIC_BOARD_UI","FX_SCREEN_COLOR_DRAIN"]),
"S13":("resolution","Chai Circuit restored","What survives without signal?","warmth, friendship and bill comedy restore the room",["warm power return","quiz answer/bill callback","samosa split"],["BG_CAFE_WARM_RESTORED","CHAR_TRIO_RELEASE","PROP_REAL_QUIZ_BOARD","PROP_TRIPLE_RECEIPT","PROP_SAMOSA_PLATTER"]),
"S14":("callback_or_season_thread","Table 7 aftermath","What does round two want in the exam world?","Golu chooses verification and a specific chit hook carries forward",["official network check","broken-bars clue","planted Table 7 chit payoff"],["BG_TABLE7_AFTER_RAIN","CHAR_TRIO_FINAL_V2","PROP_OFFICIAL_NETWORK_NOTICE","PROP_BROKEN_BARS_STICKER","PROP_ROCKY_PHONE_V2"]),
}

def sha(p:Path)->str:return hashlib.sha256(p.read_bytes()).hexdigest()
def words(s:str)->int:return len(re.findall(r"[\w’'-]+",s,re.UNICODE))
def desired(s:str)->float:return max(1.5,words(s)/2.45+0.22*len(re.findall(r"[,.!?…—]",s)))
def ts(sec:float)->str:
 ms=max(0,round(sec*1000));h,ms=divmod(ms,3600000);m,ms=divmod(ms,60000);s,ms=divmod(ms,1000);return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
def dump(name:str,data:dict):
 p=EP/name;p.write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n");return p

text=SCRIPT.read_text(encoding="utf-8")
scenes=[]
for line in text.splitlines():
 m=SCENE_RE.match(line.strip())
 if m:
  sid,title,sm,ss,em,es=m.groups();start=int(sm)*60+int(ss);end=int(em)*60+int(es)
  beat,loc,q,change,intents,assets=SCENE_META[sid]
  scenes.append({"id":sid,"title":title,"start":start,"end":end,"beat":beat,"location":loc,"question":q,"change":change,"shot_intents":intents,"assets":assets})
if len(scenes)!=14 or scenes[0]["start"]!=0 or scenes[-1]["end"]!=510 or any(a["end"]!=b["start"] for a,b in zip(scenes,scenes[1:])):raise SystemExit("scene timeline drift")

scene=None;pending=None;counts=Counter();cues=[]
for raw in text.splitlines():
 line=raw.strip();m=SCENE_RE.match(line)
 if m:scene=m.group(1);pending=None;continue
 b=BOLD.match(line)
 if b:
  s=SPEAKER.match(b.group(1).strip());pending=(s.group(1).upper(),s.group(2)) if s and scene else None;continue
 if pending and line and not line.startswith(("#","---")):
  counts[scene]+=1;sp,delivery=pending;cues.append({"id":f"{scene}-{counts[scene]:03d}","scene":scene,"cue_in_scene":counts[scene],"speaker":sp,"delivery":delivery,"dialogue":line,"recording_state":"not_recorded","rights_state":"unverified","lip_sync_state":"not_started"});pending=None

selection={"version":2,"episode":"tb-s01e01","status":"selected_version_b_unique_active_final_story_approval_pending","exact_system_name":"TOONBAAZI ULTIMATE EXTREME GOD TIER","active_script":"toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md","active_script_sha256":sha(SCRIPT),"creative_identity":"selected_version_b","production_revision":4,"historical_scored_baseline_sha256":"50677a878fddc0855472be808603de137721fcdeab82998d6871afee1573d0c4","preserved_predecessors":["script-v1.md","ultimate-battle/version-a-foundation-perfected.md"],"decision":"Keep one canonical selected Version B script, apply the 8:30 timing, global-craft dialogue, character-accountability, local-world texture, planted-chit continuity and logic-clarity production revision directly to it, retain V1 and Version A only as rollback/comparison evidence, and do not create a duplicate script-v2 file.","non_negotiables":["independent Toonbaazi authorship","Khattri dignity, agency, warmth and fallibility without compulsory victory","capable Rocky and Golu","current episode resolves before specific continuation hook","references remain abstract comparison only","no final-readiness claim without receipts and owner approval"],"boundaries":{"deletes_prior_work":False,"claims_final_story_approval":False,"claims_art_or_audio_exists":False,"claims_release_ready":False,"authorizes_publish":False}}
dump("active-selection.json",selection)
board={"version":2,"episode":"tb-s01e01","status":"selected_version_b_board_not_final_approval","runtime_seconds":510,"source_script":"toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md","source_sha256":sha(SCRIPT),"scenes":[{k:v for k,v in s.items() if k not in ("shot_intents","assets")} for s in scenes],"truth":"This board is generated from the one active selected Version B script. Timing remains a page plan until table read and animatic review."}
board_path=dump("active-scene-board.json",board)
cues_doc={"version":2,"episode":"tb-s01e01","source_script":selection["active_script"],"source_sha256":sha(SCRIPT),"status":"recording_not_started","language_pass":"selective_original_hinglish","audio_spec":{"sample_rate_hz":44100,"minimum_bitrate_kbps":64,"preferred_format":"wav_lossless_master"},"naming":"{cue_id}_{speaker_lower}_active.wav","cue_count":len(cues),"scenes":len(counts),"speaker_counts":dict(sorted(Counter(x["speaker"] for x in cues).items())),"cues":cues,"truth":"Cue extraction is planning only; no recording, consent, performance, rights or lip-sync is claimed."}
cues_path=dump("active-dialogue-cues.json",cues_doc)

# Three sequential edit shots per scene. Cue allocation balances estimated speech load.
shots=[];cue_to_shot={}
for s in scenes:
 dur=s["end"]-s["start"]
 cuts=[s["start"],s["start"]+round(dur/3),s["start"]+round(2*dur/3),s["end"]]
 sc=[x for x in cues if x["scene"]==s["id"]];loads=[0.0,0.0,0.0];groups=[[],[],[]]
 total=sum(desired(x["dialogue"]) for x in sc);target=total/3 if total else 0;idx=0
 for c in sc:
  if idx<2 and groups[idx] and loads[idx]+desired(c["dialogue"])>target*1.15:idx+=1
  groups[idx].append(c["id"]);loads[idx]+=desired(c["dialogue"])
 for n in range(3):
  shot={"id":f"{s['id']}-{chr(65+n)}","scene":s["id"],"start":cuts[n],"end":cuts[n+1],"frames":(cuts[n+1]-cuts[n])*30,"intent":s["shot_intents"][n],"description":f"{s['title'].title()}: {s['shot_intents'][n]}; preserve readable acting, geography and independent composition.","cues":groups[n],"assets":s["assets"],"review_state":"blueprint_only_not_rendered"}
  shots.append(shot)
  for cid in groups[n]:cue_to_shot[cid]=shot["id"]
plan={"version":2,"episode":"tb-s01e01","status":"active_blueprint_not_rendered","fps":30,"runtime_seconds":510,"source_board":"toonbaazi/production/episodes/tb-s01e01/active-scene-board.json","source_board_sha256":sha(board_path),"source_cues":"toonbaazi/production/episodes/tb-s01e01/active-dialogue-cues.json","source_cues_sha256":sha(cues_path),"shot_count":len(shots),"shots":shots,"boundaries":{"claims_animatic_exists":False,"claims_artwork_exists":False,"claims_perceptual_qc":False,"claims_owner_approval":False,"authorizes_external_publish":False},"truth":"The 42-shot active production blueprint is deterministic production input, not a rendered animatic."}
plan_path=dump("active-animatic-plan.json",plan)

# Scratch cue timing.
cue_map={x["id"]:x for x in cues};timed=[];pressure=[]
for shot in shots:
 ids=shot["cues"]
 if not ids:continue
 duration=shot["end"]-shot["start"];edge=min(1.0,duration*.08);usable=duration-2*edge;want=[desired(cue_map[x]["dialogue"]) for x in ids];spacing=.28*max(0,len(ids)-1);scale=min(1.0,(usable-spacing)/sum(want))
 if scale<.85:pressure.append({"shot":shot["id"],"scale":round(scale,3)})
 cursor=shot["start"]+edge
 for i,(cid,w) in enumerate(zip(ids,want)):
  c=cue_map[cid];d=w*scale;end=cursor+d;timed.append({"cue_id":cid,"scene":c["scene"],"shot":shot["id"],"speaker":c["speaker"],"dialogue":c["dialogue"],"word_count":words(c["dialogue"]),"target_start":round(cursor,3),"target_end":round(end,3),"target_duration":round(d,3),"timing_state":"scratch_estimate_not_performance_evidence","recording_state":"not_recorded","rights_state":"unverified"});cursor=end+(.28 if i<len(ids)-1 else 0)
timing={"version":2,"episode":"tb-s01e01","status":"scratch_timing_not_recorded","fps":30,"runtime_seconds":510,"source_plan":"toonbaazi/production/episodes/tb-s01e01/active-animatic-plan.json","source_plan_sha256":sha(plan_path),"source_cues":"toonbaazi/production/episodes/tb-s01e01/active-dialogue-cues.json","source_cues_sha256":sha(cues_path),"cue_count":len(timed),"pressure_shots":pressure,"speaker_target_seconds":dict(sorted((k,round(v,3)) for k,v in Counter({}).items())),"cues":timed,"boundaries":{"claims_audio_recorded":False,"claims_performance_approved":False,"claims_final_timing":False,"claims_rights_cleared":False},"truth":"Scratch timing is editorial estimation only."}
sp=defaultdict(float)
for x in timed:sp[x["speaker"]]+=x["target_duration"]
timing["speaker_target_seconds"]={k:round(v,3) for k,v in sorted(sp.items())}
timing_path=dump("active-dialogue-timing.json",timing)

# Review-only subtitles.
events=[]
for c in timed:
 lines=textwrap.wrap(f"{c['speaker'].title()}: {c['dialogue']}",width=42,break_long_words=False,break_on_hyphens=False);cards=[lines[i:i+2] for i in range(0,len(lines),2)];duration=c["target_end"]-c["target_start"];minimum=min(1.2,duration/len(cards));weights=[max(1,sum(map(len,x))) for x in cards];extra=max(0,duration-minimum*len(cards));cursor=c["target_start"]
 for i,(card,w) in enumerate(zip(cards,weights),1):
  end=c["target_end"] if i==len(cards) else cursor+minimum+extra*w/sum(weights);events.append({"cue_id":c["cue_id"],"part":i,"parts":len(cards),"speaker":c["speaker"],"start":round(cursor,3),"end":round(end,3),"lines":card});cursor=end
blocks=[f"{i}\n{ts(e['start'])} --> {ts(e['end'])}\n"+"\n".join(e["lines"]) for i,e in enumerate(events,1)]
srt=EP/"active-subtitles.srt";srt.write_text("\n\n".join(blocks)+"\n",encoding="utf-8")
subs={"version":2,"episode":"tb-s01e01","status":"scratch_subtitles_not_human_reviewed","language":"Hinglish-Latin","source_timing":"toonbaazi/production/episodes/tb-s01e01/active-dialogue-timing.json","source_timing_sha256":sha(timing_path),"output_srt":"toonbaazi/production/episodes/tb-s01e01/active-subtitles.srt","output_srt_sha256":sha(srt),"cue_count":len(timed),"event_count":len(events),"maximum_characters_per_line":42,"maximum_lines_per_event":2,"minimum_event_duration_seconds":round(min(e["end"]-e["start"] for e in events),3),"maximum_estimated_characters_per_second":round(max(sum(map(len,e["lines"]))/(e["end"]-e["start"]) for e in events),3),"events":events,"boundaries":{"claims_human_review":False,"claims_final_audio_alignment":False,"claims_accessibility_complete":False,"claims_release_ready":False},"truth":"Generated from active scratch timing, not final audio."}
dump("active-subtitles.json",subs)

# Asset manifest and deterministic priority board.
uses=defaultdict(list)
for shot in shots:
 for aid in shot["assets"]:uses[aid].append(shot["id"])
def kind(a):
 return "background" if a.startswith("BG_") else "character_pose_or_performance" if a.startswith("CHAR_") else "effect" if a.startswith("FX_") else "prop_or_interface"
assets=[]
for aid,shot_ids in sorted(uses.items()):
 first=int(shot_ids[0][1:3]);scene_uses={shot[:3] for shot in shot_ids}
 priority="P0" if first<=4 or len(scene_uses)>=2 or aid in {"PROP_PUBLIC_BOARD_V2","PROP_GOLU_PHONE_V2","CHAR_TRIO_NIGHT"} else "P1" if first<=10 else "P2"
 assets.append({"id":aid,"kind":kind(aid),"shots":shot_ids,"priority":priority,"creation_state":"not_created","provenance_state":"missing","rights_state":"unverified","approval_state":"not_reviewed"})
manifest={"version":2,"episode":"tb-s01e01","status":"requirements_only_assets_not_created","source_plan":"toonbaazi/production/episodes/tb-s01e01/active-animatic-plan.json","source_plan_sha256":sha(plan_path),"required_assets":len(assets),"assets":assets,"boundaries":{"claims_assets_created":False,"claims_provenance_verified":False,"claims_rights_cleared":False,"claims_art_approved":False},"truth":"Requirements are not artwork or rights evidence."}
manifest_path=dump("active-animatic-assets.json",manifest)
lanes={"identity_and_cold_open":[],"story_progression":[],"climax_and_carry":[]}
for a in assets:
 lanes["identity_and_cold_open" if a["priority"]=="P0" else "story_progression" if a["priority"]=="P1" else "climax_and_carry"].append(a["id"])
board2={"version":2,"episode":"tb-s01e01","status":"priority_board_assets_not_created","source_manifest":"toonbaazi/production/episodes/tb-s01e01/active-animatic-assets.json","source_manifest_sha256":sha(manifest_path),"priority_counts":dict(sorted(Counter(a["priority"] for a in assets).items())),"lanes":lanes,"assets":assets,"boundaries":manifest["boundaries"],"truth":"Priority is sequencing guidance, not completion evidence."}
dump("active-asset-board.json",board2)

language={"version":2,"episode":"tb-s01e01","status":"selective_page_pass_requires_table_read_and_owner_review","source_script":"toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md","source_sha256":sha(SCRIPT),"comparisons":[
{"scene":"S08","speaker":"ROCKY","clean":"Ye drama band kar. Villain chahiye toh mujhe banao.","selective":"Ye bakchodi band kar. Villain chahiye toh mujhe banao.","bleeped":"Ye bak— band kar. Villain chahiye toh mujhe banao.","selected_on_page":"selective","function":"protective pressure burst"},
{"scene":"S10","speaker":"KHATTRI","clean":"Phone todne ki zarurat nahi. Iski bekaar script todni hai.","selective":"Phone todne ki zarurat nahi. Iski bakwaas script todni hai.","bleeped":"Phone todne ki zarurat nahi. Iski b— script todni hai.","selected_on_page":"selective","function":"rare precise low-volume rejection"},
{"scene":"S11","speaker":"GOLU","clean":"Sach bhi tere liye content hai? Band ho ja.","selective":"Sach bhi tere liye content hai? Bhaad mein ja.","bleeped":"Sach bhi tere liye content hai? Bhaa— mein ja.","selected_on_page":"selective","function":"emotion-first refusal of exploitation"}],"hard_rejects":["protected-trait slur","owner humiliation","real-person harassment","copied catchphrase or cadence","profanity as episode identity","quantity quota"],"boundaries":{"claims_table_read_winner":False,"claims_owner_language_approval":False,"claims_platform_safety":False},"truth":"Selective lines are page choices only; clean/selective/bleep comparison remains mandatory in table read."}
dump("active-language-pass.json",language)

pack={"version":2,"episode":"tb-s01e01","status":"page_tournament_not_owner_approved_or_audience_tested","evidence_cap":80,"titles":[{"id":"T1","text":"Pyaar, Wi-Fi aur Dhokha"},{"id":"T2","text":"Har Phone Par Golu"},{"id":"T3","text":"Secret Choose Karo"},{"id":"T4","text":"Café Ne Sabko Expose Kar Diya"},{"id":"T5","text":"Golu Ka Fake Pyaar LIVE"},{"id":"T6","text":"Phone Neeche Rakho"}],"thumbnails":[{"id":"H1","concept":"Golu foreground; thirty cyan phones behind; red CHOOSE ONE SECRET board; no invented admirer face","focal_elements":3},{"id":"H2","concept":"Khattri portrait at 82 percent while Rocky shields him and Golu hesitates","focal_elements":3},{"id":"H3","concept":"Trio phones face-down against a panicking cyan board","focal_elements":2},{"id":"H4","concept":"Warm restored trio versus one dying cyan screen, broken-bars-zero clue small but readable","focal_elements":3}],"recommended_pair":{"title_id":"T1","thumbnail_id":"H2","state":"page_recommendation_not_owner_approved","reason":"Keeps the balanced trio title while making Khattri's framed-villain conflict, Rocky's protection and Golu's choice visible without presenting Golu as the whole show."},"tests":[{"id":"title_only","state":"pending_real_impressions"},{"id":"thumbnail_only","state":"pending_real_impressions"}],"boundaries":{"claims_rendered_thumbnail":False,"claims_mobile_test":False,"claims_audience_sample":False,"claims_ctr_result":False,"claims_owner_approval":False},"truth":"Page tournament is not audience evidence."}
dump("active-packaging.json",pack)

contract=ROOT/"toonbaazi/production/receipt-contract.json"
readiness={"version":2,"episode":"tb-s01e01","purpose":"Prepare exact selected-Version-B review inputs without manufacturing external evidence, rights clearance, performance results or owner approval.","sources":{
"active_selection":{"path":"toonbaazi/production/episodes/tb-s01e01/active-selection.json","sha256":sha(EP/"active-selection.json")},
"script":{"path":"toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md","sha256":sha(SCRIPT)},
"dialogue_cues":{"path":"toonbaazi/production/episodes/tb-s01e01/active-dialogue-cues.json","sha256":sha(cues_path),"cue_count":len(cues),"scene_count":len(scenes),"speaker_counts":cues_doc["speaker_counts"]},
"scene_board":{"path":"toonbaazi/production/episodes/tb-s01e01/active-scene-board.json","sha256":sha(board_path),"runtime_seconds":510,"scene_count":len(scenes)},
"animatic_plan":{"path":"toonbaazi/production/episodes/tb-s01e01/active-animatic-plan.json","sha256":sha(plan_path),"shot_count":len(shots),"cue_count":len(cues)},
"animatic_assets":{"path":"toonbaazi/production/episodes/tb-s01e01/active-animatic-assets.json","sha256":sha(manifest_path),"asset_count":len(assets)},
"dialogue_timing":{"path":"toonbaazi/production/episodes/tb-s01e01/active-dialogue-timing.json","sha256":sha(timing_path),"cue_count":len(cues),"pressure_shots":len(pressure)},
"asset_production_board":{"path":"toonbaazi/production/episodes/tb-s01e01/active-asset-board.json","sha256":sha(EP/"active-asset-board.json"),"asset_count":len(assets)},
"scratch_subtitles":{"path":"toonbaazi/production/episodes/tb-s01e01/active-subtitles.json","sha256":sha(EP/"active-subtitles.json"),"cue_count":len(cues),"event_count":len(events)},
"scratch_subtitles_srt":{"path":"toonbaazi/production/episodes/tb-s01e01/active-subtitles.srt","sha256":sha(srt)},
"language_comparison":{"path":"toonbaazi/production/episodes/tb-s01e01/active-language-pass.json","sha256":sha(EP/"active-language-pass.json"),"comparison_count":3},
"receipt_contract":{"path":"toonbaazi/production/receipt-contract.json","sha256":hashlib.sha256(contract.read_bytes()).hexdigest()}},
"receipt_readiness":{
"originality-review.json":{"packet_state":"prepared_waiting_independent_reviewer","external_receipt_state":"pending","inputs":["exact active script hash","reference-removal test","anti-copy transformation rules"],"cannot_be_self_attested":True},
"platform-policy-review.json":{"packet_state":"prepared_waiting_current_official_sources","external_receipt_state":"pending","inputs":["exact active script hash","five official policy topics","45-day source freshness","six exact-candidate assessments"],"cannot_be_self_attested":True},
"table-read.json":{"packet_state":"prepared_waiting_performers","external_receipt_state":"pending","inputs":[f"{len(cues)} ordered cues across {len(scenes)} scenes","clean/selective/bleep comparison","consent before recording","unclear-line log"],"cannot_be_self_attested":True},
"animatic-qc.json":{"packet_state":"prepared_waiting_animatic","external_receipt_state":"pending","inputs":["510-second board","14 scenes and 42 shots",f"{len(cues)} cues exactly once","63 rights-unverified assets","mobile text, pacing and story clarity"],"cannot_be_self_attested":True},
"rights-clearance.json":{"packet_state":"inventory_prepared_waiting_lawful_evidence","external_receipt_state":"pending","categories":{"script":"pending independent originality and policy review","visuals":"pending provenance and license evidence","voices":"pending consent and usage grant","music":"pending original or licensed evidence","sfx":"pending per-effect license evidence","thumbnail":"pending final provenance and clearance"},"cannot_be_self_attested":True},
"render-qc.json":{"packet_state":"checklist_prepared_waiting_final_render","external_receipt_state":"pending","inputs":["decode checks","510-second comparison",f"{len(cues)}-cue lip-sync review","technical QC"],"cannot_be_self_attested":True},
"owner-approval.json":{"packet_state":"not_actionable_until_other_six_receipts_verify","external_receipt_state":"pending","owner_actionable_now":False,"cannot_be_self_attested":True}},
"boundaries":{"claims_any_receipt_verified":False,"claims_rights_cleared":False,"claims_render_exists":False,"claims_owner_approval":False,"authorizes_recording":False,"authorizes_external_publish":False,"contains_credentials_or_personal_data":False},"truth":"Active-script packets are prepared inputs only; external evidence remains pending."}
dump("active-evidence-readiness.json",readiness)
print(json.dumps({"script_sha256":sha(SCRIPT),"runtime_seconds":510,"scenes":len(scenes),"shots":len(shots),"cues":len(cues),"timing_pressure_shots":len(pressure),"subtitle_events":len(events),"assets":len(assets),"priorities":board2["priority_counts"]},indent=2))
