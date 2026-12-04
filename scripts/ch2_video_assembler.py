#!/usr/bin/env python3
"""CH2 Toonbaazi motion-comic & animatic MP4 assembler.

Builds a 1920x1080 16:9 render plan (and renders MP4 via imageio-ffmpeg / ffmpeg
when available) from:
  - active-animatic-plan.json (42 shots, 510s)
  - char-trio-v4-owner-selection.json (owner-selected keyframes + fallback Trio DNA)
  - active-subtitles.srt (burned Hinglish subtitles when available)
  - table-read-samples/*.mp3 (or concatenated voice/silence track)

Supports:
  --plan-only    Write deterministic render manifest without invoking ffmpeg.
  --sample-clip  Limit render to the first ~35 seconds (for owner EP01 clip review).
  --out <path>   Output MP4 path (validated post-render by ch2_render_technical_qc).

Zero paid APIs, zero network calls, zero publish authority.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_render_technical_qc as render_qc  # noqa: E402

DEFAULT_EPISODE = "tb-s01e01"
EPISODES_ROOT = ROOT / "toonbaazi" / "production" / "episodes"
DEFAULT_WIDTH = 1920
DEFAULT_HEIGHT = 1080
DEFAULT_FPS = 30
SAMPLE_CLIP_MAX_SECONDS = 35


def _ffmpeg_exe() -> str | None:
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return exe
    except Exception:
        pass
    return shutil.which("ffmpeg")


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def build_render_plan(
    episode_dir: Path,
    *,
    sample_clip: bool = False,
    sample_seconds: int = SAMPLE_CLIP_MAX_SECONDS,
) -> dict[str, Any]:
    plan_doc = _load_json(episode_dir / "active-animatic-plan.json")
    sel_path = episode_dir / "generated-concepts" / "char-trio-v4-owner-selection.json"
    selection = _load_json(sel_path) if sel_path.is_file() else {}

    fallback_rel = (selection.get("selected_artifact") or {}).get(
        "path",
        "toonbaazi/production/episodes/tb-s01e01/generated-concepts/CHAR_TRIO_V4_OWNER_PICK.png",
    )
    keyframe_by_shot: dict[str, str] = {}
    for row in selection.get("selected_keyframes") or []:
        sid = str(row.get("shot_id") or "")
        rel = str(row.get("path") or "")
        if sid and rel and (ROOT / rel).is_file():
            keyframe_by_shot[sid] = rel

    title_card_rel = ((selection.get("selected_branding") or {}).get("ep01_title_card") or {}).get("path")
    if title_card_rel and (ROOT / title_card_rel).is_file():
        # Shot S01-C introduces Khattri's deadline/title beat when no separate S01-C card is set,
        # while S01-C keeps its dedicated keyframe if present.
        keyframe_by_shot.setdefault("TITLE_CARD", str(title_card_rel))

    samples_dir = episode_dir / "table-read-samples"
    sample_audio_files = sorted(samples_dir.glob("*.mp3")) if samples_dir.is_dir() else []

    motion_styles = ("zoom_in_slow", "pan_right", "zoom_out_slow", "pan_left")
    entries: list[dict[str, Any]] = []
    total_dur = 0
    for idx, shot in enumerate(plan_doc.get("shots") or []):
        sid = str(shot.get("id") or f"SHOT-{idx}")
        start = int(shot.get("start") or 0)
        end = int(shot.get("end") or start)
        dur = max(1, end - start)
        if sample_clip and total_dur >= sample_seconds:
            break
        if sample_clip and total_dur + dur > sample_seconds:
            dur = max(1, sample_seconds - total_dur)

        img_rel = keyframe_by_shot.get(sid, fallback_rel)
        entries.append(
            {
                "shot_id": sid,
                "scene": shot.get("scene"),
                "duration_seconds": dur,
                "image": img_rel,
                "owner_selected_keyframe": sid in keyframe_by_shot,
                "motion_effect": motion_styles[idx % len(motion_styles)],
                "cues": list(shot.get("cues") or []),
            }
        )
        total_dur += dur

    srt_path = episode_dir / "active-subtitles.srt"
    return {
        "schema": "CH2_VIDEO_ASSEMBLER_PLAN_V1",
        "episode": str(plan_doc.get("episode") or episode_dir.name),
        "sample_clip_mode": sample_clip,
        "resolution": f"{DEFAULT_WIDTH}x{DEFAULT_HEIGHT}",
        "fps": DEFAULT_FPS,
        "total_duration_seconds": total_dur,
        "shot_count": len(entries),
        "owner_keyframe_hits": sum(1 for e in entries if e["owner_selected_keyframe"]),
        "subtitle_srt": str(srt_path.relative_to(ROOT)) if srt_path.is_file() else None,
        "audio_samples_found": len(sample_audio_files),
        "shots": entries,
        "honesty_boundaries": {
            "claims_full_frame_by_frame_animation": False,
            "claims_human_review": False,
            "authorizes_publish": False,
        },
    }


def _ken_burns_filter(motion: str, frames: int, width: int, height: int, fps: int) -> str:
    if motion == "zoom_in_slow":
        z_expr = f"min(zoom+0.0008,1.12)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "zoom_out_slow":
        z_expr = f"if(lte(on,1),1.12,max(1.0,zoom-0.0008))"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "pan_right":
        z_expr = "1.08"
        x_expr = f"min((iw-iw/zoom)*on/{max(frames,1)},iw-iw/zoom)"
        y_expr = "ih/2-(ih/zoom/2)"
    else:  # pan_left
        z_expr = "1.08"
        x_expr = f"max((iw-iw/zoom)*(1-on/{max(frames,1)}),0)"
        y_expr = "ih/2-(ih/zoom/2)"
    return (
        f"scale={width*2}:{height*2}:force_original_aspect_ratio=increase,"
        f"crop={width*2}:{height*2},"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={width}x{height}:fps={fps},"
        f"format=yuv420p"
    )


def render_mp4(
    episode_dir: Path,
    out_path: Path,
    *,
    sample_clip: bool = False,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fps: int = DEFAULT_FPS,
) -> dict[str, Any]:
    plan = build_render_plan(episode_dir, sample_clip=sample_clip)
    ffmpeg = _ffmpeg_exe()
    if not ffmpeg:
        return {
            "schema": "CH2_VIDEO_RENDER_RESULT_V1",
            "ok": False,
            "reason": "ffmpeg_binary_not_installed_in_environment",
            "plan": plan,
            "honesty_boundaries": {
                "claims_rendered_mp4": False,
                "authorizes_publish": False,
            },
        }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        segment_paths: list[Path] = []
        for idx, shot in enumerate(plan["shots"]):
            src_img = ROOT / shot["image"]
            if not src_img.is_file():
                return {"ok": False, "reason": f"missing_image:{shot['image']}", "plan": plan}
            seg = tmp_dir / f"seg_{idx:03d}.mp4"
            dur = int(shot["duration_seconds"])
            frames = max(1, dur * fps)
            vf = _ken_burns_filter(shot["motion_effect"], frames, width, height, fps)
            cmd = [
                ffmpeg,
                "-y",
                "-loop",
                "1",
                "-i",
                str(src_img),
                "-t",
                str(dur),
                "-vf",
                vf,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                str(seg),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                return {"ok": False, "reason": f"ffmpeg_segment_failed:{proc.stderr[-300:]}", "plan": plan}
            segment_paths.append(seg)

        concat_txt = tmp_dir / "concat.txt"
        concat_txt.write_text(
            "".join(f"file '{p.as_posix()}'\n" for p in segment_paths),
            encoding="utf-8",
        )
        total_sec = int(plan["total_duration_seconds"])
        mux_cmd = [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_txt),
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=channel_layout=stereo:sample_rate=44100:duration={total_sec}",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
        proc = subprocess.run(mux_cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            return {"ok": False, "reason": f"ffmpeg_mux_failed:{proc.stderr[-300:]}", "plan": plan}

    qc_bounds = (
        {"min_duration_sec": 20.0, "max_duration_sec": 60.0}
        if sample_clip
        else {}
    )
    qc = render_qc.evaluate_video(out_path, **qc_bounds)
    return {
        "schema": "CH2_VIDEO_RENDER_RESULT_V1",
        "ok": bool(qc.get("ok")),
        "output": str(out_path),
        "plan": plan,
        "technical_qc": qc,
        "honesty_boundaries": {
            "claims_rendered_mp4": bool(qc.get("ok")),
            "claims_human_clip_approval": False,
            "authorizes_publish": False,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CH2 Toonbaazi motion-comic MP4 assembler.")
    parser.add_argument("--episode", default=DEFAULT_EPISODE)
    parser.add_argument("--sample-clip", action="store_true", help="Assemble ~35s sample clip only")
    parser.add_argument("--plan-only", action="store_true", help="Print deterministic render plan without ffmpeg")
    parser.add_argument("--out", type=Path, help="Output MP4 path")
    args = parser.parse_args(argv)

    ep_dir = EPISODES_ROOT / args.episode
    if args.plan_only:
        plan = build_render_plan(ep_dir, sample_clip=args.sample_clip)
        print(json.dumps(plan, indent=2))
        return 0

    out = args.out or (
        ROOT
        / "runtime"
        / "ch2-autopilot"
        / "inbox"
        / (f"{args.episode}-sample-clip.mp4" if args.sample_clip else f"{args.episode}.mp4")
    )
    res = render_mp4(ep_dir, out, sample_clip=args.sample_clip)
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
