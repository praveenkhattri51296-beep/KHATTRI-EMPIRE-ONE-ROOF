#!/usr/bin/env python3
"""Build deterministic recording cues from the current approved-for-review EP01 script.

This creates a work manifest, not voice, consent, acting approval or lip-sync proof.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

ROOT=Path(__file__).resolve().parents[1]
SCRIPT_REL="toonbaazi/production/episodes/tb-s01e01/script-v1.md"
OUTPUT_REL="toonbaazi/production/episodes/tb-s01e01/dialogue-cues-v1.json"
SCENE=re.compile(r"^##\s+(S\d{2})\b")
BOLD=re.compile(r"^\*\*(.+?)\*\*$")
SPEAKER=re.compile(r"^(KHATTRI|ROCKY|GOLU|STAFF)(?:\s*\((.+)\))?$",re.IGNORECASE)


def build(root: Path=ROOT) -> dict[str,Any]:
    path=root/SCRIPT_REL;text=path.read_text(encoding="utf-8")
    scene=None;pending=None;counters={};cues=[]
    for raw in text.splitlines():
        line=raw.strip()
        scene_match=SCENE.match(line)
        if scene_match:
            scene=scene_match.group(1);pending=None;continue
        bold=BOLD.match(line)
        if bold:
            match=SPEAKER.match(bold.group(1).strip())
            pending=(match.group(1).upper(),match.group(2)) if match and scene else None
            continue
        if pending and line and not line.startswith(("#","---")):
            counters[scene]=counters.get(scene,0)+1
            speaker,delivery=pending
            cues.append({
                "id":f"{scene}-{counters[scene]:03d}","scene":scene,"cue_in_scene":counters[scene],
                "speaker":speaker,"delivery":delivery,"dialogue":line,
                "recording_state":"not_recorded","rights_state":"unverified","lip_sync_state":"not_started",
            })
            pending=None
    return {
        "version":1,"episode":"tb-s01e01","source_script":SCRIPT_REL,
        "source_sha256":hashlib.sha256(text.encode()).hexdigest(),
        "status":"recording_not_started","audio_spec":{"sample_rate_hz":44100,"minimum_bitrate_kbps":64,"preferred_format":"wav_lossless_master"},
        "naming":"{cue_id}_{speaker_lower}_v1.wav","cue_count":len(cues),"scenes":len(counters),"cues":cues,
        "truth":"Cue extraction is production planning only. Recording, performer consent, acting quality, rights and lip-sync remain separate evidence gates.",
    }


def main() -> int:
    data=build();path=ROOT/OUTPUT_REL;path.write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps({"output":OUTPUT_REL,"cues":data["cue_count"],"scenes":data["scenes"],"source_sha256":data["source_sha256"]},indent=2))
    return 0


if __name__=="__main__":raise SystemExit(main())
