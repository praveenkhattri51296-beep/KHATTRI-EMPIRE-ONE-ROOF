#!/usr/bin/env python3
"""Build review-only Hinglish subtitles from deterministic scratch dialogue timing."""
from __future__ import annotations

import hashlib
import json
import textwrap
from collections import Counter
from pathlib import Path

try:
    from scripts.nonarchive_verification import read_bounded, verify_outputs
except ModuleNotFoundError:
    from nonarchive_verification import read_bounded, verify_outputs

ROOT = Path(__file__).resolve().parents[1]
EPISODE = ROOT / "toonbaazi/production/episodes/tb-s01e01"
TIMING_PATH = EPISODE / "dialogue-timing-v1.json"
OUTPUT_SRT = EPISODE / "subtitles-hinglish-scratch-v1.srt"
OUTPUT_MANIFEST = EPISODE / "subtitles-hinglish-scratch-v1.json"
MAX_LINE = 42
MAX_LINES = 2

source_bytes = read_bounded(TIMING_PATH)
source = json.loads(source_bytes)
if (not isinstance(source.get('cues'), list) or len(source['cues']) > 1000
        or any(not isinstance(cue.get('dialogue'), str) or len(cue['dialogue']) > 4000 for cue in source['cues'])):
    raise ValueError('subtitle input exceeds structural limits')
events = []


def timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    secs, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{milliseconds:03d}"


def cards(speaker: str, dialogue: str) -> list[list[str]]:
    labelled = f"{speaker.title()}: {dialogue}"
    lines = textwrap.wrap(labelled, width=MAX_LINE, break_long_words=False, break_on_hyphens=False)
    return [lines[index:index + MAX_LINES] for index in range(0, len(lines), MAX_LINES)]


for cue in source["cues"]:
    cue_cards = cards(cue["speaker"], cue["dialogue"])
    if not cue_cards or len(events) + len(cue_cards) > 2000:
        raise ValueError('subtitle event budget exceeded')
    weights = [max(1, sum(len(line) for line in card)) for card in cue_cards]
    duration = cue["target_end"] - cue["target_start"]
    minimum = min(1.2, duration / len(cue_cards))
    distributable = max(0.0, duration - minimum * len(cue_cards))
    cursor = cue["target_start"]
    for part, (card, weight) in enumerate(zip(cue_cards, weights), start=1):
        event_duration = minimum + distributable * weight / sum(weights)
        end = cue["target_end"] if part == len(cue_cards) else cursor + event_duration
        events.append({
            "cue_id": cue["cue_id"],
            "part": part,
            "parts": len(cue_cards),
            "speaker": cue["speaker"],
            "start": round(cursor, 3),
            "end": round(end, 3),
            "lines": card,
        })
        cursor = end

srt_blocks = []
for index, event in enumerate(events, start=1):
    srt_blocks.append(f"{index}\n{timestamp(event['start'])} --> {timestamp(event['end'])}\n" + "\n".join(event["lines"]))
srt_bytes = ("\n\n".join(srt_blocks) + "\n").encode("utf-8")

manifest = {
    "version": 1,
    "episode": source["episode"],
    "status": "scratch_subtitles_not_human_reviewed",
    "language": "Hinglish-Latin",
    "source_timing": str(TIMING_PATH.relative_to(ROOT)),
    "source_timing_sha256": hashlib.sha256(source_bytes).hexdigest(),
    "output_srt": str(OUTPUT_SRT.relative_to(ROOT)),
    "output_srt_sha256": hashlib.sha256(srt_bytes).hexdigest(),
    "cue_count": source["cue_count"],
    "event_count": len(events),
    "maximum_characters_per_line": MAX_LINE,
    "maximum_lines_per_event": MAX_LINES,
    "minimum_event_duration_seconds": round(min(event["end"] - event["start"] for event in events), 3),
    "maximum_estimated_characters_per_second": round(max(sum(len(line) for line in event["lines"]) / (event["end"] - event["start"]) for event in events), 3),
    "speaker_event_counts": dict(sorted(Counter(event["speaker"] for event in events).items())),
    "events": events,
    "required_human_review": [
        "natural reading speed and shot context",
        "joke intent and pause preservation",
        "speaker labels only where clarity requires them",
        "Romanization consistency and proper-name glossary",
        "mobile safe-area and on-screen-text collision",
        "final audio alignment after approved performance"
    ],
    "boundaries": {
        "claims_translation_reviewed": False,
        "claims_timing_human_approved": False,
        "claims_final_audio_alignment": False,
        "claims_accessibility_complete": False,
        "claims_release_ready": False,
        "authorizes_external_publish": False
    },
    "truth": "Scratch subtitles are generated from estimated dialogue timing, not approved audio. Human language, accessibility and final-audio review remain mandatory."
}
verify_outputs({OUTPUT_SRT: srt_bytes, OUTPUT_MANIFEST: (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")})
print(json.dumps({"srt": str(OUTPUT_SRT.relative_to(ROOT)), "manifest": str(OUTPUT_MANIFEST.relative_to(ROOT)), "cues": source["cue_count"], "events": len(events), "max_line": MAX_LINE}, indent=2))
