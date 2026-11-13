#!/usr/bin/env python3
"""Build deterministic scratch timing for every EP01 dialogue cue.

Timings are edit/table-read targets, not recorded-performance measurements.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

try:
    from scripts.nonarchive_verification import read_bounded, verify_outputs
except ModuleNotFoundError:
    from nonarchive_verification import read_bounded, verify_outputs

ROOT = Path(__file__).resolve().parents[1]
EPISODE = ROOT / "toonbaazi/production/episodes/tb-s01e01"
PLAN_PATH = EPISODE / "animatic-plan-v1.json"
CUES_PATH = EPISODE / "dialogue-cues-v1.json"
OUTPUT = EPISODE / "dialogue-timing-v1.json"

plan_bytes = read_bounded(PLAN_PATH)
cues_bytes = read_bounded(CUES_PATH)
plan = json.loads(plan_bytes)
cues_doc = json.loads(cues_bytes)
if (not isinstance(plan.get('shots'), list) or not isinstance(cues_doc.get('cues'), list)
        or len(plan['shots']) > 1000 or len(cues_doc['cues']) > 1000
        or any(not isinstance(shot.get('cues'), list) or len(shot['cues']) > 1000 for shot in plan['shots'])
        or sum(len(shot['cues']) for shot in plan['shots']) > 2000):
    raise ValueError('timing input exceeds structural limits')
cues = {row["id"]: row for row in cues_doc["cues"]}
rows = []
pressure = []


def words(text: str) -> int:
    return len(re.findall(r"[\w’'-]+", text, flags=re.UNICODE))


def pause_weight(text: str) -> float:
    return 0.22 * len(re.findall(r"[,.!?…—]", text))


for shot in plan["shots"]:
    cue_ids = shot["cues"]
    if not cue_ids:
        continue
    duration = shot["end"] - shot["start"]
    edge = min(1.0, duration * 0.08)
    usable = duration - 2 * edge
    desired = [max(1.2, words(cues[cue_id]["dialogue"]) / 2.45 + pause_weight(cues[cue_id]["dialogue"])) for cue_id in cue_ids]
    spacing = 0.28 * max(0, len(cue_ids) - 1)
    available_dialogue = usable - spacing
    scale = min(1.0, available_dialogue / sum(desired))
    if scale < 0.85:
        pressure.append({"shot": shot["id"], "scale": round(scale, 3), "reason": "scratch timing is tight; table read must verify or shot timing must change"})
    cursor = shot["start"] + edge
    for index, (cue_id, target) in enumerate(zip(cue_ids, desired), start=1):
        cue = cues[cue_id]
        target *= scale
        start = cursor
        end = start + target
        rows.append({
            "cue_id": cue_id,
            "scene": cue["scene"],
            "shot": shot["id"],
            "speaker": cue["speaker"],
            "dialogue": cue["dialogue"],
            "word_count": words(cue["dialogue"]),
            "target_start": round(start, 3),
            "target_end": round(end, 3),
            "target_duration": round(target, 3),
            "pre_roll_frames": 6,
            "post_roll_frames": 6,
            "timing_state": "scratch_estimate_not_performance_evidence",
            "recording_state": cue["recording_state"],
            "rights_state": cue["rights_state"],
        })
        cursor = end + (0.28 if index < len(cue_ids) else 0)

speaker_seconds = Counter()
for row in rows:
    speaker_seconds[row["speaker"]] += row["target_duration"]

document = {
    "version": 1,
    "episode": plan["episode"],
    "status": "scratch_timing_not_recorded",
    "fps": plan["fps"],
    "runtime_seconds": plan["runtime_seconds"],
    "source_plan": str(PLAN_PATH.relative_to(ROOT)),
    "source_plan_sha256": hashlib.sha256(plan_bytes).hexdigest(),
    "source_cues": str(CUES_PATH.relative_to(ROOT)),
    "source_cues_sha256": hashlib.sha256(cues_bytes).hexdigest(),
    "cue_count": len(rows),
    "speaker_target_seconds": {speaker: round(value, 3) for speaker, value in sorted(speaker_seconds.items())},
    "pressure_shots": pressure,
    "cues": rows,
    "table_read_rules": [
        "Do not force a performer to hit scratch timing at the cost of natural acting.",
        "Record consent before any voice capture.",
        "Keep at least six frames of editable pre-roll and post-roll in the selected take.",
        "Log unclear or forced lines and revise the script before lip-sync.",
        "Rebuild this manifest if the source plan or cue text changes."
    ],
    "boundaries": {
        "claims_performer_consent": False,
        "claims_audio_recorded": False,
        "claims_performance_approved": False,
        "claims_lip_sync_complete": False,
        "claims_voice_rights_cleared": False,
        "authorizes_voice_imitation": False,
        "authorizes_external_publish": False
    },
    "truth": "These timings are deterministic editorial estimates. Human table-read timing replaces them only through a verified receipt."
}
verify_outputs({OUTPUT: (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode('utf-8')})
print(json.dumps({"output": str(OUTPUT.relative_to(ROOT)), "cues": len(rows), "pressure_shots": len(pressure), "speaker_target_seconds": document["speaker_target_seconds"]}, indent=2))
