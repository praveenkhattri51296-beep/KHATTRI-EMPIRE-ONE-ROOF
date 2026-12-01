#!/usr/bin/env python3
"""Automated (non-human) table-read timing QC for a CH2 episode.

This deliberately replaces the *human*-listener requirement in
table_read_review_gate.py with an explicit, honestly-labeled AUTOMATED
check, per the owner's 2026-12-01 in-conversation instruction (see
toonbaazi/production/owner-autonomy-grant.json): the owner will personally
listen only at voice-selection time and at the final sample-clip-review
time, and does not want a separate manual table-read step for every
episode. This script is what replaces that human step for routine timing
QC. It never claims a human listened, never claims final voice quality,
and never authorizes publishing -- it only checks whether the WRITTEN
dialogue fits the timing budget the script itself already assigned each
cue (toonbaazi/production/episodes/tb-s01e01/active-table-read-packet.json
target_duration, built by scripts/build_dialogue_timing.py).

Two kinds of evidence per cue, always labeled which one was used:
  - "measured": a real synthesized-audio duration, read from an optional
    sidecar measurements file (schema: [{"cue_id": ..., "measured_duration_sec": ...}, ...]).
    Produced once per episode by actually generating TTS audio for a
    sample of cues and measuring the file (see table-read-samples/ for
    EP01's one-time sample).
  - "estimated": the same deterministic words/2.45 + punctuation-pause
    formula scripts/build_dialogue_timing.py already uses to build the
    target_duration in the first place, recomputed independently here as
    a second, no-audio-needed opinion. Pure stdlib, no network, no TTS
    dependency -- can run in CI forever without any extra service.

A cue is flagged "timing_risk" only if its evidence duration exceeds its
own target_duration by more than TOLERANCE_PCT, i.e. the written dialogue
plausibly cannot be spoken inside the window the script already budgeted.
Coming in UNDER target is never a risk -- it just means there is slack for
natural pauses, reactions and comedic timing a flat read-through does not
capture.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EPISODE_DIR = ROOT / "toonbaazi/production/episodes/tb-s01e01"
PACKET_PATH = EPISODE_DIR / "active-table-read-packet.json"
MEASUREMENTS_PATH = EPISODE_DIR / "table-read-samples" / "measured-vs-target.json"
REPORT_PATH = EPISODE_DIR / "automated-table-read-report.json"
TOLERANCE_PCT = 10.0  # a cue is only "at risk" if estimated/measured speech would overrun its budget by more than this


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _words(text: str) -> int:
    return len(re.findall(r"[\w'-]+", text, flags=re.UNICODE))


def _pause_weight(text: str) -> float:
    return 0.22 * len(re.findall(r"[,.!?…—]", text))


def _estimate_seconds(text: str) -> float:
    # Same formula as scripts/build_dialogue_timing.py, recomputed
    # independently (not just re-read) as a second opinion.
    return max(0.3, _words(text) / 2.45 + _pause_weight(text))


def load_measurements() -> dict[str, float]:
    if not MEASUREMENTS_PATH.is_file():
        return {}
    try:
        rows = json.loads(MEASUREMENTS_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(rows, list):
        return {}
    out: dict[str, float] = {}
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("cue_id"), str) and isinstance(row.get("measured_duration_sec"), (int, float)):
            out[row["cue_id"]] = float(row["measured_duration_sec"])
    return out


def evaluate(root: Path = ROOT) -> dict:
    packet = json.loads(PACKET_PATH.read_text(encoding="utf-8"))
    measured = load_measurements()
    cues = [cue for scene in packet["scenes"] for cue in scene["cues"]]

    rows = []
    risk = []
    measured_count = 0
    for cue in cues:
        cue_id = cue["id"]
        target = cue["target_duration"]
        if cue_id in measured:
            evidence_kind = "measured_real_tts_audio"
            duration = measured[cue_id]
            measured_count += 1
        else:
            evidence_kind = "estimated_text_heuristic"
            duration = round(_estimate_seconds(cue["dialogue"]), 3)
        over_pct = round((duration - target) / target * 100, 1) if target else 0.0
        is_risk = over_pct > TOLERANCE_PCT
        if is_risk:
            risk.append(cue_id)
        rows.append({
            "cue_id": cue_id,
            "scene": cue["scene"],
            "speaker": cue["speaker"],
            "target_duration": target,
            "evidence_kind": evidence_kind,
            "evidence_duration_sec": duration,
            "over_target_pct": over_pct,
            "timing_risk": is_risk,
        })

    ok = not risk
    return {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "episode": packet["episode"],
        "candidate_sha256": packet["candidate_sha256"],
        "packet_sha256": _sha256(PACKET_PATH),
        "tolerance_pct": TOLERANCE_PCT,
        "cue_count": len(rows),
        "cues_with_real_audio_measurement": measured_count,
        "cues_with_text_estimate_only": len(rows) - measured_count,
        "timing_risk_cues": risk,
        "automated_table_read_passed": ok,
        "cues": rows,
        "listener": "AUTOMATED_AI_NOT_A_HUMAN",
        "state": "AUTOMATED_TIMING_QC_PASSED" if ok else "AUTOMATED_TIMING_QC_FOUND_RISK",
        "boundaries": {
            "claims_human_listened": False,
            "claims_final_voice_quality": False,
            "claims_rights_clearance": False,
            "claims_owner_approval": False,
            "claims_release_ready": False,
            "authorizes_publish": False,
        },
        "truth": (
            "This checks only whether the WRITTEN dialogue plausibly fits the timing "
            "window the script itself already budgeted per cue, using either a real "
            "synthesized-audio measurement or a deterministic text-length estimate "
            "(never a human listener). It says nothing about comedic delivery, final "
            "character voice quality, rights, owner approval or release readiness. "
            "Per the owner's own 2026-12-01 instruction, the owner's own listening "
            "happens at voice-selection time and at the final sample-clip review, "
            "not as a separate per-episode table-read step."
        ),
    }


def main() -> int:
    report = evaluate()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False, sort_keys=False), encoding="utf-8")
    return 0 if report["automated_table_read_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
