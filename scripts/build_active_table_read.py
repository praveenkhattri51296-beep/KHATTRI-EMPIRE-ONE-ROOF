#!/usr/bin/env python3
"""Build a consent-gated table-read packet for active Selected Version B.

The output is rehearsal preparation only. It records no voice, obtains no consent,
and cannot promote the candidate without human listening evidence.
"""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EP = ROOT / "toonbaazi/production/episodes/tb-s01e01"
SCRIPT = EP / "ultimate-battle/version-b-event-level.md"
CUES = EP / "active-dialogue-cues.json"
TIMING = EP / "active-dialogue-timing.json"
LANGUAGE = EP / "active-language-pass.json"
CHARACTERS = ROOT / "toonbaazi/characters.json"
PACKET = EP / "active-table-read-packet.json"
PAGE = ROOT / "dashboard/table-read.html"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


script_hash = sha(SCRIPT)
cues_doc = load(CUES)
timing_doc = load(TIMING)
language = load(LANGUAGE)
characters = load(CHARACTERS)["characters"]
timing = {row["cue_id"]: row for row in timing_doc["cues"]}
variants = {(row["scene"], row["speaker"]): row for row in language["comparisons"]}
scene_rows: dict[str, list[dict]] = defaultdict(list)

for cue in cues_doc["cues"]:
    timed = timing[cue["id"]]
    row = {
        "id": cue["id"],
        "scene": cue["scene"],
        "speaker": cue["speaker"],
        "dialogue": cue["dialogue"],
        "target_start": timed["target_start"],
        "target_end": timed["target_end"],
        "target_duration": timed["target_duration"],
        "recording_state": "not_recorded",
        "consent_state": "not_verified",
        "human_listening_state": "not_started",
    }
    variant = variants.get((cue["scene"], cue["speaker"]))
    if variant and cue["dialogue"] == variant["selective"]:
        row["language_variants"] = {
            "clean": variant["clean"],
            "selective": variant["selective"],
            "bleeped": variant["bleeped"],
            "function": variant["function"],
        }
    scene_rows[cue["scene"]].append(row)

performance = {}
for name in ("Khattri", "Rocky", "Golu"):
    character = characters[name]
    performance[name.upper()] = {
        "dialogue_rhythm": character["dialogue_rhythm"],
        "motive": character["motive"],
        "vulnerability": character["vulnerability"],
        "performance_modes": character["performance_modes"],
        "imitation_forbidden": True,
    }

packet = {
    "version": 2,
    "episode": "tb-s01e01",
    "candidate": "Selected Version B — Production Revision 4",
    "production_revision": 4,
    "candidate_sha256": script_hash,
    "source_script": str(SCRIPT.relative_to(ROOT)),
    "status": "packet_ready_recording_and_consent_not_started",
    "runtime_seconds": 510,
    "scene_count": len(scene_rows),
    "cue_count": len(cues_doc["cues"]),
    "speaker_counts": cues_doc["speaker_counts"],
    "language_comparison_count": len(language["comparisons"]),
    "performance_guides": performance,
    "scenes": [{"id": scene, "cues": rows} for scene, rows in sorted(scene_rows.items())],
    "session_checklist": [
        "verify every performer or authorized voice source before recording",
        "record explicit usage consent and intended platforms",
        "read the exact candidate hash aloud into the session slate",
        "perform clean, selective and bleeped alternatives for the three marked pressure beats",
        "log unclear lines, forced jokes, dead air, emotional misses and accidental imitation",
        "measure actual scene and episode timing",
        "do not select winners until human listening notes exist",
        "do not publish rehearsal audio",
    ],
    "required_receipt_fields": [
        "candidate_sha256",
        "session_date_utc",
        "performer_or_voice_source_ids",
        "consent_evidence_paths",
        "human_listener_ids",
        "actual_scene_timings",
        "unclear_line_log",
        "language_variant_decisions",
        "performance_notes",
        "signed_disposition",
    ],
    "boundaries": {
        "claims_audio_recorded": False,
        "claims_performer_consent": False,
        "claims_human_listening": False,
        "claims_table_read_passed": False,
        "claims_voice_rights": False,
        "authorizes_external_publish": False,
    },
    "truth": "This exact-hash packet removes preparation ambiguity. It is not a recording, consent receipt, performance score, human review or release approval.",
}
PACKET.write_text(json.dumps(packet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

payload = json.dumps(packet, ensure_ascii=False).replace("</", "<\\/")
page = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>🎙️ Toonbaazi EP01 Table Read</title><style>
:root{{--bg:#0a0e15;--panel:#121a27;--line:#29364a;--ink:#edf3fc;--muted:#9ba9bc;--gold:#e3b85d;--green:#43d989;--red:#ff737b}}*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui}}header{{position:sticky;top:0;z-index:3;background:#0a0e15ee;border-bottom:1px solid var(--line);padding:16px 24px}}h1{{margin:0;font-size:clamp(22px,4vw,36px)}}.truth{{color:var(--gold);font-weight:800}}main{{max-width:1100px;margin:auto;padding:20px}}.summary,.scene{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px;margin-bottom:14px}}.chips{{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}}.chip{{border:1px solid var(--line);border-radius:99px;padding:6px 10px}}.blocked{{color:var(--red)}}.ok{{color:var(--green)}}.cue{{padding:12px 0;border-top:1px solid var(--line)}}.cue:first-child{{border-top:0}}.speaker{{color:var(--gold);font-weight:850}}.timing{{color:var(--muted);font-variant-numeric:tabular-nums}}.variants{{margin-top:8px;padding:10px;border-left:3px solid var(--gold);background:#0c121d}}button{{background:#e7edf7;color:#07101c;border:0;border-radius:9px;padding:9px 13px;font-weight:800}}@media(max-width:600px){{header{{position:static}}main{{padding:12px}}}}
</style></head><body><header><div class="truth">🏆 ULTIMATE · 🔒 EXACT HASH · ⛔ NO RECORDING CLAIM</div><h1>🎙️ TOONBAAZI EP01 — Active Table Read</h1></header><main><section class="summary"><div id="summary"></div><div class="chips"><span class="chip">🎬 14 scenes</span><span class="chip">🗣️ 47 cues</span><span class="chip">⏱️ 8:30</span><span class="chip blocked">Consent pending</span><span class="chip blocked">Human listening pending</span></div><button id="expand">Expand/collapse all</button><p class="truth">Packet ready ≠ table read passed.</p></section><div id="scenes"></div></main><script type="application/json" id="data">{payload}</script><script>
const d=JSON.parse(document.getElementById('data').textContent),esc=x=>String(x).replace(/[&<>"']/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));summary.innerHTML=`<b>Candidate:</b> ${{esc(d.candidate)}}<br><b>SHA-256:</b> <code>${{d.candidate_sha256}}</code><br><b>Status:</b> <span class="blocked">${{d.status}}</span>`;scenes.innerHTML=d.scenes.map(s=>`<details class="scene" open><summary><b>${{s.id}}</b> · ${{s.cues.length}} cues</summary>${{s.cues.map(c=>`<div class="cue"><div><span class="speaker">${{esc(c.speaker)}} · ${{esc(c.id)}}</span> <span class="timing">${{c.target_start.toFixed(1)}}–${{c.target_end.toFixed(1)}}s</span></div><div>${{esc(c.dialogue)}}</div>${{c.language_variants?`<div class="variants"><b>Language test</b><br>Clean: ${{esc(c.language_variants.clean)}}<br>Selective: ${{esc(c.language_variants.selective)}}<br>Bleeped: ${{esc(c.language_variants.bleeped)}}</div>`:''}}</div>`).join('')}}</details>`).join('');let open=true;expand.onclick=()=>{{open=!open;document.querySelectorAll('details').forEach(x=>x.open=open)}};
</script></body></html>'''
PAGE.write_text(page, encoding="utf-8")
print(json.dumps({"ok": True, "candidate_sha256": script_hash, "scenes": len(scene_rows), "cues": len(cues_doc["cues"]), "language_comparisons": len(language["comparisons"]), "audio_recorded": False, "consent_verified": False, "table_read_passed": False}, indent=2))
