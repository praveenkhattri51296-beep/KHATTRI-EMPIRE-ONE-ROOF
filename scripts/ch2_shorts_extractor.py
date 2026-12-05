#!/usr/bin/env python3
"""CH2 Toonbaazi Vertical 9:16 Shorts Extractor & Canon Lock Validator.

Enforces the CH2 canon lock (`toonbaazi/series-canon.json` +
`config/channel-dna.json`):
  - `shorts: "derived_only_after_finished_episode"`
  - `shorts_are_derived: true`
  - Main episode must exist and pass Technical QC (300-600s, 720p+/1080p)
    before any 9:16 Short can be extracted.

Improvements over raw horizontal crop:
  - Dynamic speaker-centered 9:16 vertical crop (`1080x1920`) aligned to
    GOLU (left), ROCKY (center), KHATTRI (right) instead of blind center crop.
  - Selects high-retention Hinglish comedy/mystery hooks (`20-40s`) directly
    from `plan_expanded_cuts` timestamps.
  - Preserves -14 LUFS mastered audio + faststart MP4 atom.
  - Zero paid APIs, zero publish authority (`authorizes_publish: false`).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_2d_rig_engine as rig2d  # noqa: E402
from scripts import ch2_render_technical_qc as render_qc  # noqa: E402
from scripts import ch2_video_assembler as assembler  # noqa: E402

SERIES_CANON_PATH = ROOT / "toonbaazi" / "series-canon.json"
CHANNEL_DNA_PATH = ROOT / "config" / "channel-dna.json"
DEFAULT_EPISODE = "tb-s01e01"
SHORTS_WIDTH = 1080
SHORTS_HEIGHT = 1920

# High-retention vertical highlight windows per scene
DEFAULT_SHORT_SPECS: list[dict[str, Any]] = [
    {
        "short_id": "SHORT-01",
        "scene": "S01",
        "title_hook": "Democracy Kisne On Kar Di? | Toonbaazi #shorts",
        "cues": ["S01-001", "S01-002", "S01-003"],
        "focus_speaker": "GOLU",
    },
    {
        "short_id": "SHORT-02",
        "scene": "S02",
        "title_hook": "Fan Band Hai, Bharam Full Speed Pe | Toonbaazi #shorts",
        "cues": ["S02-001", "S02-002", "S02-003", "S02-004", "S02-005"],
        "focus_speaker": "KHATTRI",
    },
    {
        "short_id": "SHORT-03",
        "scene": "S03",
        "title_hook": "Cafe Mein Signal Ka Chakkar | Toonbaazi #shorts",
        "cues": ["S03-001", "S03-002"],
        "focus_speaker": "ROCKY",
    },
]


def inspect_shorts_locks() -> dict[str, Any]:
    """Read real repo lock state for CH2 Shorts."""
    canon = json.loads(SERIES_CANON_PATH.read_text(encoding="utf-8")) if SERIES_CANON_PATH.is_file() else {}
    dna = json.loads(CHANNEL_DNA_PATH.read_text(encoding="utf-8")) if CHANNEL_DNA_PATH.is_file() else {}
    canon_rule = str((canon.get("format") or {}).get("shorts") or "")
    dna_derived = bool((dna.get("rules") or {}).get("shorts_are_derived"))
    return {
        "canon_lock_present": canon_rule == "derived_only_after_finished_episode" and dna_derived,
        "series_canon_shorts_rule": canon_rule,
        "channel_dna_shorts_are_derived": dna_derived,
        "requires_finished_episode_qc": True,
        "vertical_target_resolution": f"{SHORTS_WIDTH}x{SHORTS_HEIGHT}",
    }


def build_shorts_plan(
    episode_dir: Path,
    *,
    finished_video: Path | None = None,
) -> dict[str, Any]:
    ep_dir = episode_dir.resolve()
    locks = inspect_shorts_locks()
    expanded = assembler.plan_expanded_cuts(ep_dir)

    # Map each base cue_id to its start/end timestamps inside the 7-8 min episode timeline
    cue_windows: dict[str, tuple[float, float]] = {}
    t_cursor = 0.0
    for cut in expanded["cuts"]:
        dur = float(cut["duration_seconds"])
        base_cid = str(cut.get("base_cue_id") or cut.get("cue_id") or "")
        if base_cid:
            prev_start, _ = cue_windows.get(base_cid, (t_cursor, t_cursor + dur))
            cue_windows[base_cid] = (prev_start, round(t_cursor + dur, 2))
        t_cursor = round(t_cursor + dur, 2)

    items: list[dict[str, Any]] = []
    for spec in DEFAULT_SHORT_SPECS:
        starts = [cue_windows[c][0] for c in spec["cues"] if c in cue_windows]
        ends = [cue_windows[c][1] for c in spec["cues"] if c in cue_windows]
        if not starts or not ends:
            continue
        start_s = round(min(starts), 2)
        end_s = round(min(max(ends), start_s + 45.0), 2)
        dur_s = round(max(15.0, end_s - start_s), 2)
        spk = str(spec["focus_speaker"]).upper()
        ax, _ay = rig2d.CHARACTER_ANCHORS.get(spk, (0.50, 0.36))
        items.append(
            {
                "short_id": spec["short_id"],
                "scene": spec["scene"],
                "title_hook": spec["title_hook"],
                "start_seconds": start_s,
                "end_seconds": round(start_s + dur_s, 2),
                "duration_seconds": dur_s,
                "focus_speaker": spk,
                "speaker_anchor_x": ax,
                "resolution": f"{SHORTS_WIDTH}x{SHORTS_HEIGHT}",
            }
        )

    finished_exists = bool(finished_video and finished_video.is_file())
    return {
        "schema": "CH2_SHORTS_EXTRACTOR_PLAN_V1",
        "episode": expanded["episode"],
        "locks": locks,
        "finished_episode_path": str(finished_video) if finished_video else None,
        "finished_episode_present": finished_exists,
        "shorts_count": len(items),
        "shorts": items,
        "honesty_boundaries": {
            "shorts_derived_only_after_finished_episode": True,
            "authorizes_publish": False,
        },
    }


def extract_shorts(
    episode_dir: Path,
    finished_video: Path,
    out_dir: Path,
) -> dict[str, Any]:
    """Fail-closed 9:16 vertical Short extraction from an already-finished,
    Technical-QC-verified 7-8 min CH2 main episode MP4."""
    locks = inspect_shorts_locks()
    if not locks["canon_lock_present"]:
        return {"ok": False, "reason": "shorts_canon_lock_missing", "locks": locks}

    if not finished_video.is_file():
        return {
            "ok": False,
            "reason": "finished_episode_required_before_shorts",
            "finished_video": str(finished_video),
            "locks": locks,
        }

    ep_qc = render_qc.evaluate_video(
        finished_video, min_duration_sec=300.0, max_duration_sec=600.0
    )
    if not ep_qc.get("ok"):
        return {
            "ok": False,
            "reason": "finished_episode_failed_technical_qc",
            "technical_qc": ep_qc,
            "locks": locks,
        }

    ffmpeg = assembler._ffmpeg_exe()
    if not ffmpeg:
        return {"ok": False, "reason": "ffmpeg_binary_not_installed_in_environment", "locks": locks}

    plan = build_shorts_plan(episode_dir, finished_video=finished_video)
    out_dir.mkdir(parents=True, exist_ok=True)
    rendered: list[dict[str, Any]] = []
    for item in plan["shorts"]:
        out_mp4 = out_dir / f"{plan['episode']}-{item['short_id'].lower()}.mp4"
        ax = float(item["speaker_anchor_x"])
        # Crop 9:16 vertical slice centered around active speaker anchor from 16:9 1080p source
        vf = (
            f"crop=ih*9/16:ih:max(0\\,min(iw-ih*9/16\\,iw*{ax:.3f}-ih*9/32)):0,"
            f"scale={SHORTS_WIDTH}:{SHORTS_HEIGHT}:flags=lanczos,"
            "eq=contrast=1.03:saturation=1.06,format=yuv420p"
        )
        cmd = [
            ffmpeg,
            "-y",
            "-ss",
            f"{item['start_seconds']:.2f}",
            "-t",
            f"{item['duration_seconds']:.2f}",
            "-i",
            str(finished_video),
            "-vf",
            vf,
            "-af",
            "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-c:v",
            "libx264",
            "-crf",
            "18",
            "-preset",
            "veryfast",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            return {"ok": False, "reason": f"ffmpeg_short_failed:{proc.stderr[-250:]}", "plan": plan}
        rendered.append({"short_id": item["short_id"], "output": str(out_mp4), "title_hook": item["title_hook"]})

    return {
        "schema": "CH2_SHORTS_EXTRACTION_RESULT_V1",
        "ok": True,
        "episode": plan["episode"],
        "extracted_shorts": rendered,
        "honesty_boundaries": {
            "shorts_derived_only_after_finished_episode": True,
            "authorizes_publish": False,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CH2 Toonbaazi vertical 9:16 Shorts extractor (post-episode lock).")
    parser.add_argument("--episode", default=DEFAULT_EPISODE)
    parser.add_argument("--finished-video", type=Path, default=ROOT / "runtime" / "ch2-autopilot" / "inbox" / "tb-s01e01.mp4")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "runtime" / "ch2-autopilot" / "shorts")
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args(argv)

    ep_dir = ROOT / "toonbaazi" / "production" / "episodes" / args.episode
    if args.plan_only:
        print(json.dumps(build_shorts_plan(ep_dir, finished_video=args.finished_video), indent=2))
        return 0
    res = extract_shorts(ep_dir, args.finished_video, args.out_dir)
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
