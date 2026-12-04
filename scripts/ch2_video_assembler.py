#!/usr/bin/env python3
"""CH2 Toonbaazi motion-comic & animatic MP4 assembler (V3).

Builds a 1920x1080 16:9 render plan (and renders MP4 via imageio-ffmpeg / ffmpeg
+ Pillow + viseme_timing_engine when available) from:
  - active-animatic-plan.json (42 shots, 510s)
  - active-dialogue-cues.json (47 cues: speaker + Hinglish dialogue)
  - char-trio-v4-owner-selection.json (owner-selected title card + keyframes + Trio DNA)
  - table-read-samples/*.mp3 (real cue audio, plus optional --rehearsal-tts via edge-tts)
  - viseme_timing_engine (live mouth-shape cues per shot) + gentle procedural café ambience bed

Supports:
  --plan-only      Write deterministic render manifest without invoking ffmpeg.
  --sample-clip    Limit render to the first ~35 seconds (for owner EP01 clip review).
  --rehearsal-tts  Synthesize rehearsal scratch voice for unrecorded cues via edge-tts
                   (strictly rehearsal_only; never claims commercial voice approval).
  --out <path>     Output MP4 path (validated post-render by ch2_render_technical_qc).

Zero paid APIs, zero publish authority.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_render_technical_qc as render_qc  # noqa: E402
from scripts import viseme_timing_engine as viseme_engine  # noqa: E402

DEFAULT_EPISODE = "tb-s01e01"
EPISODES_ROOT = ROOT / "toonbaazi" / "production" / "episodes"
DEFAULT_WIDTH = 1920
DEFAULT_HEIGHT = 1080
DEFAULT_FPS = 30
SAMPLE_CLIP_MAX_SECONDS = 35

REHEARSAL_VOICES = {
    "ROCKY": "en-IN-PrabhatNeural",
    "GOLU": "hi-IN-MadhurNeural",
    "KHATTRI": "en-IN-PrabhatNeural",
    "PROFESSOR": "en-IN-NeerjaNeural",
}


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
    cues_path = episode_dir / "active-dialogue-cues.json"
    cues_doc = _load_json(cues_path) if cues_path.is_file() else {}
    cue_map = {str(c.get("id")): c for c in (cues_doc.get("cues") or []) if c.get("id")}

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
    samples_dir = episode_dir / "table-read-samples"
    sample_audio_files = sorted(samples_dir.glob("*.mp3")) if samples_dir.is_dir() else []

    motion_styles = ("zoom_in_slow", "pan_right", "zoom_out_slow", "pan_left")
    entries: list[dict[str, Any]] = []
    total_dur = 0

    if not sample_clip and title_card_rel and (ROOT / str(title_card_rel)).is_file():
        entries.append(
            {
                "shot_id": "TITLE-CARD",
                "scene": "INTRO",
                "duration_seconds": 3,
                "image": str(title_card_rel),
                "owner_selected_keyframe": True,
                "motion_effect": "zoom_in_slow",
                "cues": [],
                "dialogue_lines": [
                    {
                        "cue_id": "TITLE",
                        "speaker": "TOONBAAZI EP01",
                        "dialogue": "Dost Ka Signal — Kahani Cafe Se!",
                    }
                ],
                "audio_sample": None,
            }
        )
        total_dur += 3

    for idx, shot in enumerate(plan_doc.get("shots") or []):
        sid = str(shot.get("id") or f"SHOT-{idx}")
        start = int(shot.get("start") or 0)
        end = int(shot.get("end") or start)
        dur = max(1, end - start)
        if sample_clip and total_dur >= sample_seconds:
            break
        if sample_clip and total_dur + dur > sample_seconds:
            dur = max(1, sample_seconds - total_dur)

        shot_cues = list(shot.get("cues") or [])
        dialogue_lines: list[dict[str, str]] = []
        audio_sample_rel: str | None = None
        for cid in shot_cues:
            c = cue_map.get(cid)
            if c:
                dialogue_lines.append(
                    {
                        "cue_id": cid,
                        "speaker": str(c.get("speaker") or ""),
                        "dialogue": str(c.get("dialogue") or ""),
                    }
                )
            sample_mp3 = samples_dir / f"{cid}.mp3"
            if audio_sample_rel is None and sample_mp3.is_file():
                audio_sample_rel = str(sample_mp3.relative_to(ROOT))

        img_rel = keyframe_by_shot.get(sid, fallback_rel)
        entries.append(
            {
                "shot_id": sid,
                "scene": shot.get("scene"),
                "duration_seconds": dur,
                "image": img_rel,
                "owner_selected_keyframe": sid in keyframe_by_shot,
                "motion_effect": motion_styles[idx % len(motion_styles)],
                "cues": shot_cues,
                "dialogue_lines": dialogue_lines,
                "audio_sample": audio_sample_rel,
            }
        )
        total_dur += dur

    srt_path = episode_dir / "active-subtitles.srt"
    return {
        "schema": "CH2_VIDEO_ASSEMBLER_PLAN_V3",
        "episode": str(plan_doc.get("episode") or episode_dir.name),
        "sample_clip_mode": sample_clip,
        "resolution": f"{DEFAULT_WIDTH}x{DEFAULT_HEIGHT}",
        "fps": DEFAULT_FPS,
        "total_duration_seconds": total_dur,
        "shot_count": len(entries),
        "quality_tier": "10X_POLISHED_V4_CPU_PLUS_COLAB_GPU_HOOKS",
        "owner_keyframe_hits": sum(1 for e in entries if e["owner_selected_keyframe"]),
        "audio_sample_hits": sum(1 for e in entries if e["audio_sample"]),
        "subtitle_srt": str(srt_path.relative_to(ROOT)) if srt_path.is_file() else None,
        "audio_samples_found": len(sample_audio_files),
        "title_card_present": bool(title_card_rel and (ROOT / str(title_card_rel)).is_file()),
        "shots": entries,
        "honesty_boundaries": {
            "claims_full_frame_by_frame_animation": False,
            "claims_human_review": False,
            "authorizes_publish": False,
        },
    }


def _burn_subtitle_overlay(
    src_img: Path,
    dst_img: Path,
    shot: dict[str, Any],
    *,
    mouth_shape: str = "C",
) -> Path:
    """Render TOONBAAZI badge, speaker avatar + viseme indicator & Hinglish subtitle bar."""
    try:
        from PIL import Image, ImageDraw, ImageFont  # type: ignore
    except Exception:
        return src_img

    img = Image.open(src_img).convert("RGBA")
    w, h = img.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    try:
        font_badge = ImageFont.truetype("DejaVuSans-Bold.ttf", max(20, int(h * 0.022)))
        font_speaker = ImageFont.truetype("DejaVuSans-Bold.ttf", max(24, int(h * 0.028)))
        font_body = ImageFont.truetype("DejaVuSans.ttf", max(26, int(h * 0.031)))
    except Exception:
        font_badge = ImageFont.load_default()
        font_speaker = ImageFont.load_default()
        font_body = ImageFont.load_default()

    # Top-right channel watermark pill + shot label
    pill_w, pill_h = int(w * 0.20), int(h * 0.055)
    pill_x, pill_y = w - pill_w - int(w * 0.03), int(h * 0.03)
    draw.rounded_rectangle(
        [(pill_x, pill_y), (pill_x + pill_w, pill_y + pill_h)],
        radius=14,
        fill=(15, 18, 28, 195),
        outline=(255, 196, 61, 220),
        width=2,
    )
    draw.text(
        (pill_x + 16, pill_y + 12),
        f"TOONBAAZI • {shot.get('shot_id', '')}",
        fill=(255, 212, 82, 255),
        font=font_badge,
    )

    lines = shot.get("dialogue_lines") or []
    if lines:
        bar_h = max(130, int(h * 0.17))
        bar_top = h - bar_h - int(h * 0.03)
        margin = int(w * 0.05)
        draw.rounded_rectangle(
            [(margin, bar_top), (w - margin, bar_top + bar_h)],
            radius=20,
            fill=(10, 12, 20, 215),
            outline=(255, 196, 61, 235),
            width=3,
        )

        # Mini animated speaker badge + viseme mouth shape indicator on left of bar
        cx, cy = margin + 52, bar_top + bar_h // 2
        draw.ellipse([(cx - 30, cy - 30), (cx + 30, cy + 30)], fill=(255, 196, 61, 240))
        mouth_open = {"X": 2, "A": 4, "B": 8, "C": 13, "D": 18, "E": 12, "F": 9}.get(mouth_shape, 10)
        draw.ellipse(
            [(cx - 14, cy + 4 - mouth_open // 2), (cx + 14, cy + 4 + mouth_open // 2)],
            fill=(24, 16, 20, 255),
        )
        draw.ellipse([(cx - 13, cy - 12), (cx - 6, cy - 5)], fill=(24, 16, 20, 255))
        draw.ellipse([(cx + 6, cy - 12), (cx + 13, cy - 5)], fill=(24, 16, 20, 255))

        first = lines[0]
        speaker = first.get("speaker") or "TOONBAAZI"
        text = first.get("dialogue") or ""
        draw.text((margin + 102, bar_top + 18), f"{speaker}:", fill=(255, 204, 64, 255), font=font_speaker)
        wrapped = textwrap.fill(text, width=58)
        draw.text((margin + 102, bar_top + 56), wrapped, fill=(248, 248, 250, 255), font=font_body)

    composed = Image.alpha_composite(img, overlay).convert("RGB")
    composed.save(dst_img, format="PNG")
    return dst_img


async def _synthesize_edge_tts(text: str, voice: str, out_mp3: Path) -> bool:
    try:
        import edge_tts  # type: ignore

        comm = edge_tts.Communicate(text, voice)
        await comm.save(str(out_mp3))
        return out_mp3.is_file() and out_mp3.stat().st_size > 0
    except Exception:
        return False


def _prepare_shot_audio(
    ffmpeg: str,
    shot: dict[str, Any],
    dur: int,
    tmp_dir: Path,
    idx: int,
    *,
    rehearsal_tts: bool,
) -> tuple[Path, bool, str, list[dict[str, Any]]]:
    """Return (audio_m4a, used_rehearsal_tts, dominant_viseme_shape, full_mouth_cues)."""
    out_audio = tmp_dir / f"aud_{idx:03d}.m4a"
    wav_probe = tmp_dir / f"aud_{idx:03d}.wav"
    used_rehearsal = False

    src_audio: Path | None = None
    if shot.get("audio_sample"):
        cand = ROOT / str(shot["audio_sample"])
        if cand.is_file():
            src_audio = cand

    if src_audio is None and rehearsal_tts and (shot.get("dialogue_lines") or []):
        line_clips: list[Path] = []
        for l_idx, line in enumerate(shot.get("dialogue_lines") or []):
            dlg = str(line.get("dialogue") or "").strip()
            if not dlg:
                continue
            speaker = str(line.get("speaker") or "").upper()
            voice = REHEARSAL_VOICES.get(speaker, "en-IN-PrabhatNeural")
            tts_mp3 = tmp_dir / f"tts_{idx:03d}_{l_idx:02d}.mp3"
            if asyncio.run(_synthesize_edge_tts(dlg, voice, tts_mp3)):
                line_clips.append(tts_mp3)
        if len(line_clips) == 1:
            src_audio = line_clips[0]
            used_rehearsal = True
        elif len(line_clips) > 1:
            concat_txt = tmp_dir / f"tts_concat_{idx:03d}.txt"
            concat_txt.write_text(
                "\n".join(f"file '{p.as_posix()}'" for p in line_clips) + "\n",
                encoding="utf-8",
            )
            merged_mp3 = tmp_dir / f"tts_{idx:03d}_merged.mp3"
            cat_proc = subprocess.run(
                [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c:a", "libmp3lame", "-q:a", "2", str(merged_mp3)],
                capture_output=True,
                text=True,
                check=False,
            )
            if cat_proc.returncode == 0 and merged_mp3.is_file():
                src_audio = merged_mp3
                used_rehearsal = True
            else:
                src_audio = line_clips[0]
                used_rehearsal = True

    if src_audio is not None:
        # Mix voice with subtle warm low-level café room ambience + -14 LUFS loudness polish
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(src_audio),
            "-f",
            "lavfi",
            "-i",
            f"anoisesrc=color=pink:amplitude=0.012:duration={dur}",
            "-filter_complex",
            f"[0:a]apad=whole_dur={dur},atrim=0:{dur},aformat=sample_rates=48000:channel_layouts=stereo[v];"
            f"[1:a]lowpass=f=450,volume=0.22,atrim=0:{dur}[bg];"
            f"[v][bg]amix=inputs=2:duration=shortest:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[out]",
            "-map",
            "[out]",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(out_audio),
        ]
    else:
        cmd = [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"anoisesrc=color=pink:amplitude=0.008:duration={dur}",
            "-af",
            "lowpass=f=420,volume=0.2",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(out_audio),
        ]
    subprocess.run(cmd, capture_output=True, text=True, check=True)

    dominant_mouth = "X"
    mouth_cues: list[dict[str, Any]] = []
    if src_audio is not None:
        wav_proc = subprocess.run(
            [ffmpeg, "-y", "-i", str(src_audio), "-ar", "16000", "-ac", "1", str(wav_probe)],
            capture_output=True,
            text=True,
            check=False,
        )
        if wav_proc.returncode == 0 and wav_probe.is_file():
            try:
                cues = viseme_engine.extract_visemes(wav_probe)
                mouth_cues = list(cues.get("mouthCues") or [])
                active = [c["value"] for c in mouth_cues if c.get("value") != "X"]
                if active:
                    dominant_mouth = max(set(active), key=active.count)
            except Exception:
                dominant_mouth = "D"

    return out_audio, used_rehearsal, dominant_mouth, mouth_cues


def _ken_burns_filter(motion: str, frames: int, width: int, height: int, fps: int, dur: int) -> str:
    n = max(frames, 1)
    # Smooth cosine-eased progress 0..1 so camera starts & stops silky-smooth
    ease = f"(0.5-0.5*cos(PI*on/{n}))"
    if motion == "zoom_in_slow":
        z_expr = f"1.0+0.12*{ease}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "zoom_out_slow":
        z_expr = f"1.12-0.12*{ease}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "pan_right":
        z_expr = "1.08"
        x_expr = f"(iw-iw/zoom)*{ease}"
        y_expr = "ih/2-(ih/zoom/2)"
    else:  # pan_left
        z_expr = "1.08"
        x_expr = f"(iw-iw/zoom)*(1-{ease})"
        y_expr = "ih/2-(ih/zoom/2)"
    fade_out_st = max(0.0, float(dur) - 0.22)
    return (
        f"scale={width*2}:{height*2}:force_original_aspect_ratio=increase,"
        f"crop={width*2}:{height*2},"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={width}x{height}:fps={fps},"
        f"vignette=PI/6,"
        f"fade=t=in:st=0:d=0.22,fade=t=out:st={fade_out_st:.2f}:d=0.22,"
        f"format=yuv420p"
    )


def render_mp4(
    episode_dir: Path,
    out_path: Path,
    *,
    sample_clip: bool = False,
    rehearsal_tts: bool = False,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fps: int = DEFAULT_FPS,
) -> dict[str, Any]:
    plan = build_render_plan(episode_dir, sample_clip=sample_clip)
    ffmpeg = _ffmpeg_exe()
    if not ffmpeg:
        return {
            "schema": "CH2_VIDEO_RENDER_RESULT_V3",
            "ok": False,
            "reason": "ffmpeg_binary_not_installed_in_environment",
            "plan": plan,
            "honesty_boundaries": {
                "claims_rendered_mp4": False,
                "authorizes_publish": False,
            },
        }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    rehearsal_tts_used = False
    visemes_used: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        segment_paths: list[Path] = []
        for idx, shot in enumerate(plan["shots"]):
            src_img = ROOT / shot["image"]
            if not src_img.is_file():
                return {"ok": False, "reason": f"missing_image:{shot['image']}", "plan": plan}
            dur = int(shot["duration_seconds"])
            aud_path, used_tts, mouth_shape, _mouth_cues = _prepare_shot_audio(
                ffmpeg, shot, dur, tmp_dir, idx, rehearsal_tts=rehearsal_tts
            )
            rehearsal_tts_used = rehearsal_tts_used or used_tts
            visemes_used.append(mouth_shape)

            composited = _burn_subtitle_overlay(
                src_img, tmp_dir / f"frame_{idx:03d}.png", shot, mouth_shape=mouth_shape
            )

            seg = tmp_dir / f"seg_{idx:03d}.mp4"
            frames = max(1, dur * fps)
            vf = _ken_burns_filter(shot["motion_effect"], frames, width, height, fps, dur)
            cmd = [
                ffmpeg,
                "-y",
                "-loop",
                "1",
                "-i",
                str(composited),
                "-i",
                str(aud_path),
                "-t",
                str(dur),
                "-vf",
                vf,
                "-c:v",
                "libx264",
                "-crf",
                "18",
                "-preset",
                "medium",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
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
        mux_cmd = [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_txt),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
        proc = subprocess.run(mux_cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            return {"ok": False, "reason": f"ffmpeg_mux_failed:{proc.stderr[-300:]}", "plan": plan}

    qc_bounds = {"min_duration_sec": 20.0, "max_duration_sec": 60.0} if sample_clip else {}
    qc = render_qc.evaluate_video(out_path, **qc_bounds)
    return {
        "schema": "CH2_VIDEO_RENDER_RESULT_V3",
        "ok": bool(qc.get("ok")),
        "output": str(out_path),
        "rehearsal_only": bool(rehearsal_tts_used or sample_clip),
        "rehearsal_tts_used": rehearsal_tts_used,
        "viseme_mouth_shapes": visemes_used,
        "plan": plan,
        "technical_qc": qc,
        "honesty_boundaries": {
            "claims_rendered_mp4": bool(qc.get("ok")),
            "claims_commercial_voice_rights": False,
            "claims_human_clip_approval": False,
            "authorizes_publish": False,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CH2 Toonbaazi motion-comic MP4 assembler.")
    parser.add_argument("--episode", default=DEFAULT_EPISODE)
    parser.add_argument("--sample-clip", action="store_true", help="Assemble ~35s sample clip only")
    parser.add_argument("--rehearsal-tts", action="store_true", help="Use edge-tts rehearsal fallback for unrecorded cues")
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
    res = render_mp4(ep_dir, out, sample_clip=args.sample_clip, rehearsal_tts=args.rehearsal_tts)
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
