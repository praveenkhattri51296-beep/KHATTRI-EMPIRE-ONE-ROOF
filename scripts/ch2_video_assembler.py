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


def _probe_audio_seconds(ffmpeg: str, audio_path: Path) -> float:
    """Measure exact duration of an audio file in seconds using ffmpeg."""
    proc = subprocess.run(
        [ffmpeg, "-i", str(audio_path), "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=False,
    )
    import re as _re
    m = _re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
    if not m:
        return 3.0
    h, mins, secs = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return max(0.8, h * 3600.0 + mins * 60.0 + secs)


def _render_subtitle_overlay_png(
    dst_img: Path,
    speaker: str,
    dialogue: str,
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
) -> Path | None:
    """Render a rock-steady transparent PNG with a subtle bottom gradient scrim
    and crisp Crunchyroll/Netflix-style cinema subtitles (no smiley circle,
    no solid box, no corner watermark covering the artwork)."""
    if not dialogue.strip():
        return None
    try:
        from PIL import Image, ImageDraw, ImageFont  # type: ignore
    except Exception:
        return None

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Subtle bottom gradient scrim (bottom 18% fades gently from 0 -> 170 alpha)
    scrim_top = int(height * 0.80)
    scrim_h = height - scrim_top
    for row in range(scrim_h):
        alpha = int(175 * ((row / max(1, scrim_h - 1)) ** 1.4))
        draw.line([(0, scrim_top + row), (width, scrim_top + row)], fill=(6, 8, 14, alpha))

    try:
        font_speaker = ImageFont.truetype("DejaVuSans-Bold.ttf", max(22, int(height * 0.024)))
        font_body = ImageFont.truetype("DejaVuSans-Bold.ttf", max(28, int(height * 0.032)))
    except Exception:
        font_speaker = ImageFont.load_default()
        font_body = ImageFont.load_default()

    speaker_colors = {
        "ROCKY": (255, 209, 102, 255),
        "GOLU": (76, 201, 240, 255),
        "KHATTRI": (255, 159, 28, 255),
        "PROFESSOR": (199, 125, 255, 255),
    }
    spk_key = speaker.strip().upper()
    spk_color = speaker_colors.get(spk_key, (255, 212, 82, 255))

    wrapped = textwrap.fill(dialogue.strip(), width=56)
    lines = wrapped.splitlines()[:3]
    line_step = max(36, int(height * 0.041))
    block_bottom = height - int(height * 0.045)
    first_y = block_bottom - len(lines) * line_step

    if spk_key and spk_key != "TOONBAAZI EP01":
        draw.text(
            (width // 2, first_y - max(30, int(height * 0.031))),
            spk_key,
            fill=spk_color,
            font=font_speaker,
            anchor="mm",
            stroke_width=3,
            stroke_fill=(8, 10, 16, 245),
        )

    for i, line in enumerate(lines):
        y = first_y + i * line_step
        draw.text(
            (width // 2, y),
            line,
            fill=(250, 250, 252, 255),
            font=font_body,
            anchor="mm",
            stroke_width=4,
            stroke_fill=(8, 10, 16, 245),
        )

    overlay.save(dst_img, format="PNG")
    return dst_img


async def _synthesize_edge_tts(text: str, voice: str, out_mp3: Path) -> bool:
    try:
        import edge_tts  # type: ignore

        comm = edge_tts.Communicate(text, voice)
        await comm.save(str(out_mp3))
        return out_mp3.is_file() and out_mp3.stat().st_size > 0
    except Exception:
        return False


def _resolve_cue_audio(
    episode_dir: Path,
    cue_id: str,
    speaker: str,
    dialogue: str,
    tmp_dir: Path,
    tag: str,
    *,
    rehearsal_tts: bool,
) -> tuple[Path | None, bool, str]:
    """Resolve cue audio with strict priority:
    1. voice-cues/{cue_id}.{wav,mp3,m4a} (Chatterbox cloned locked voices / studio takes)
    2. table-read-samples/{cue_id}.mp3 (recorded table-read sample)
    3. edge-tts rehearsal fallback ONLY if rehearsal_tts=True
    Returns (path, is_rehearsal, source_kind).
    """
    voice_cues_dir = episode_dir / "voice-cues"
    for ext in ("wav", "mp3", "m4a"):
        cand = voice_cues_dir / f"{cue_id}.{ext}"
        if cand.is_file() and cand.stat().st_size > 0:
            return cand, False, "voice_cue_locked"

    sample_mp3 = episode_dir / "table-read-samples" / f"{cue_id}.mp3"
    if sample_mp3.is_file() and sample_mp3.stat().st_size > 0:
        return sample_mp3, False, "table_read_sample"

    if rehearsal_tts and dialogue.strip():
        voice = REHEARSAL_VOICES.get(speaker.strip().upper(), "en-IN-PrabhatNeural")
        tts_mp3 = tmp_dir / f"tts_{tag}.mp3"
        if asyncio.run(_synthesize_edge_tts(dialogue.strip(), voice, tts_mp3)):
            return tts_mp3, True, "rehearsal_tts"

    return None, False, "silent"


def _master_cue_audio(
    ffmpeg: str,
    src_audio: Path | None,
    dur: float,
    tmp_dir: Path,
    tag: str,
) -> tuple[Path, str, list[dict[str, Any]]]:
    """Master clean 48kHz stereo -14 LUFS audio (NO pink-noise static hiss)."""
    out_audio = tmp_dir / f"aud_{tag}.m4a"
    wav_probe = tmp_dir / f"aud_{tag}.wav"

    if src_audio is not None and src_audio.is_file():
        fade_out_st = max(0.0, dur - 0.04)
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(src_audio),
            "-af",
            f"aformat=sample_rates=48000:channel_layouts=stereo,"
            f"apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},"
            f"afade=t=in:st=0:d=0.02,afade=t=out:st={fade_out_st:.3f}:d=0.04,"
            f"loudnorm=I=-14:TP=-1.5:LRA=11",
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
            f"anullsrc=r=48000:cl=stereo:d={dur:.3f}",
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
    if src_audio is not None and src_audio.is_file():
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

    return out_audio, dominant_mouth, mouth_cues


def _speaker_focus_motion(speaker: str, default_motion: str) -> str:
    spk = speaker.strip().upper()
    if spk == "GOLU":
        return "focus_left"
    if spk == "ROCKY":
        return "focus_center"
    if spk == "KHATTRI":
        return "focus_right"
    return default_motion


def _ken_burns_filter(motion: str, frames: int, width: int, height: int, fps: int, dur: float) -> str:
    n = max(frames, 1)
    ease = f"(0.5-0.5*cos(PI*on/{n}))"
    if motion == "focus_left":
        z_expr = f"1.04+0.12*{ease}"
        x_expr = "iw*0.24-(iw/zoom/2)"
        y_expr = "ih*0.44-(ih/zoom/2)"
    elif motion == "focus_right":
        z_expr = f"1.04+0.12*{ease}"
        x_expr = "iw*0.76-(iw/zoom/2)"
        y_expr = "ih*0.44-(ih/zoom/2)"
    elif motion == "focus_center":
        z_expr = f"1.03+0.12*{ease}"
        x_expr = "iw*0.50-(iw/zoom/2)"
        y_expr = "ih*0.42-(ih/zoom/2)"
    elif motion == "zoom_in_slow":
        z_expr = f"1.0+0.10*{ease}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "zoom_out_slow":
        z_expr = f"1.10-0.10*{ease}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "pan_right":
        z_expr = "1.07"
        x_expr = f"(iw-iw/zoom)*{ease}"
        y_expr = "ih/2-(ih/zoom/2)"
    else:  # pan_left
        z_expr = "1.07"
        x_expr = f"(iw-iw/zoom)*(1-{ease})"
        y_expr = "ih/2-(ih/zoom/2)"
    fade_out_st = max(0.0, float(dur) - 0.18)
    return (
        f"scale={width*2}:{height*2}:force_original_aspect_ratio=increase,"
        f"crop={width*2}:{height*2},"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={width}x{height}:fps={fps},"
        f"vignette=PI/7,"
        f"fade=t=in:st=0:d=0.18,fade=t=out:st={fade_out_st:.2f}:d=0.18,"
        f"format=yuv420p"
    )


def _expand_render_units(
    ffmpeg: str,
    episode_dir: Path,
    full_plan: dict[str, Any],
    tmp_dir: Path,
    *,
    sample_clip: bool,
    rehearsal_tts: bool,
    sample_seconds: int = SAMPLE_CLIP_MAX_SECONDS,
) -> list[dict[str, Any]]:
    """Expand blueprint shots into tightly-paced per-cue render units so
    every spoken dialogue line gets its own synced subtitle + dynamic speaker
    framing and zero dead silence."""
    units: list[dict[str, Any]] = []
    elapsed = 0.0
    for shot in full_plan.get("shots") or []:
        if sample_clip and shot.get("shot_id") == "TITLE-CARD":
            continue
        lines = list(shot.get("dialogue_lines") or [])
        if not lines:
            lines = [{"cue_id": shot["shot_id"], "speaker": "TOONBAAZI", "dialogue": ""}]
        for l_idx, line in enumerate(lines):
            cid = str(line.get("cue_id") or f"{shot['shot_id']}-{l_idx}")
            speaker = str(line.get("speaker") or "")
            dialogue = str(line.get("dialogue") or "")
            tag = f"{len(units):03d}_{cid}"
            src_aud, is_reh, aud_kind = _resolve_cue_audio(
                episode_dir, cid, speaker, dialogue, tmp_dir, tag, rehearsal_tts=rehearsal_tts
            )
            if src_aud is not None:
                spoken_sec = _probe_audio_seconds(ffmpeg, src_aud)
                dur = round(max(1.8, spoken_sec + 0.40), 2)
            else:
                dur = float(max(2, int(shot.get("duration_seconds") or 3)))
                if sample_clip:
                    dur = min(dur, 3.0)
            if sample_clip and elapsed > 0 and elapsed + dur > sample_seconds + 2.0:
                return units
            units.append(
                {
                    "shot_id": shot["shot_id"],
                    "cue_id": cid,
                    "speaker": speaker,
                    "dialogue": dialogue,
                    "image": shot["image"],
                    "motion_effect": _speaker_focus_motion(speaker, str(shot.get("motion_effect") or "zoom_in_slow")),
                    "duration_seconds": dur,
                    "src_audio": src_aud,
                    "rehearsal_tts": is_reh,
                    "audio_kind": aud_kind,
                }
            )
            elapsed += dur
            if sample_clip and elapsed >= sample_seconds:
                return units
    return units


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
    full_plan = build_render_plan(episode_dir, sample_clip=False) if sample_clip else plan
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
    voice_sources: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        units = _expand_render_units(
            ffmpeg,
            episode_dir,
            full_plan,
            tmp_dir,
            sample_clip=sample_clip,
            rehearsal_tts=rehearsal_tts,
        )
        segment_paths: list[Path] = []
        for idx, unit in enumerate(units):
            src_img = ROOT / unit["image"]
            if not src_img.is_file():
                return {"ok": False, "reason": f"missing_image:{unit['image']}", "plan": plan}
            dur = float(unit["duration_seconds"])
            tag = f"{idx:03d}"
            aud_path, mouth_shape, _mouth_cues = _master_cue_audio(
                ffmpeg, unit["src_audio"], dur, tmp_dir, tag
            )
            rehearsal_tts_used = rehearsal_tts_used or bool(unit["rehearsal_tts"])
            visemes_used.append(mouth_shape)
            voice_sources.append(str(unit["audio_kind"]))

            sub_png = _render_subtitle_overlay_png(
                tmp_dir / f"sub_{idx:03d}.png",
                unit["speaker"],
                unit["dialogue"],
                width=width,
                height=height,
            )

            seg = tmp_dir / f"seg_{idx:03d}.mp4"
            frames = max(1, int(round(dur * fps)))
            animated_clip = episode_dir / "animated-cues" / f"{unit['cue_id']}.mp4"
            has_neural_clip = animated_clip.is_file() and animated_clip.stat().st_size > 1024
            if has_neural_clip:
                fade_out_st = max(0.25, dur - 0.18)
                vid_in_flags = ["-stream_loop", "-1", "-i", str(animated_clip)]
                vf_bg = (
                    f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                    f"crop={width}:{height},fps={fps},vignette=PI/7,"
                    f"fade=t=in:st=0:d=0.18,fade=t=out:st={fade_out_st:.2f}:d=0.18,"
                    f"format=yuv420p"
                )
            else:
                vid_in_flags = ["-loop", "1", "-i", str(src_img)]
                vf_bg = _ken_burns_filter(unit["motion_effect"], frames, width, height, fps, dur)

            if sub_png is not None and sub_png.is_file():
                cmd = [
                    ffmpeg,
                    "-y",
                    *vid_in_flags,
                    "-loop",
                    "1",
                    "-i",
                    str(sub_png),
                    "-i",
                    str(aud_path),
                    "-t",
                    f"{dur:.3f}",
                    "-filter_complex",
                    f"[0:v]{vf_bg}[bg];[bg][1:v]overlay=0:0:shortest=1,format=yuv420p[v]",
                    "-map",
                    "[v]",
                    "-map",
                    "2:a",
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
            else:
                cmd = [
                    ffmpeg,
                    "-y",
                    *vid_in_flags,
                    "-i",
                    str(aud_path),
                    "-t",
                    f"{dur:.3f}",
                    "-vf",
                    vf_bg,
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
        "render_tier": "V4_CLEAN_CINEMA_CUT_SUBTITLES_NO_HUD_CLUTTER",
        "cues_rendered": len(voice_sources),
        "voice_sources": voice_sources,
        "rehearsal_only": bool(rehearsal_tts_used),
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
