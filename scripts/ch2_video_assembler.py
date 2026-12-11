#!/usr/bin/env python3
"""CH2 Toonbaazi cinema motion-comic & animatic MP4 assembler (V5).

Builds a 1920x1080 16:9 render plan (and renders MP4 via imageio-ffmpeg / ffmpeg
+ Pillow + viseme_timing_engine) from:
  - active-animatic-plan.json (42 shots, 510s)
  - active-dialogue-cues.json (47 cues: speaker + Hinglish dialogue)
  - char-trio-v4-owner-selection.json (owner-selected title card + keyframes)
  - voice-cues/{cue_id}.{wav,mp3} (Chatterbox cloned locked voices, when present)
  - animated-cues/{cue_id}.mp4 (MuseTalk/LivePortrait clips, when present)
  - table-read-samples/*.mp3 (recorded cue audio when rehearsal_tts=False)

V5 upgrades over V3/V4:
  - Zero per-cue fade-to-black flashes (continuous anime cuts; fade only at
    episode start/end).
  - 4x Lanczos super-sampled smooth camera motion (no integer zoompan jitter
    and no wrong-corner blind speaker crops).
  - Procedural atmospheric overlays (scrolling monsoon rain streaks + lightning
    flash in S01, warm rising chai/dust bokeh in S02+) so frames stay alive.
  - Consistent per-character Hindi neural voices (hi-IN-MadhurNeural with
    character pitch/rate separation; never randomly splices mismatched scratch
    MP3s mid-scene during rehearsal mode).
  - Continuous single-pass final audio master (soft monsoon/lofi bed + speech
    compression + one-pass -14 LUFS loudnorm, zero segment-splice AAC pops).

Zero paid APIs, zero publish authority.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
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

from scripts import ch2_2d_rig_engine as rig2d_engine  # noqa: E402
from scripts import ch2_3d_blender_rig as rig3d_engine  # noqa: E402
from scripts import ch2_render_technical_qc as render_qc  # noqa: E402


def _distinct_pictures(video_path: Path, *, samples: int = 12) -> dict[str, Any]:
    """Count how many genuinely different pictures a render actually shows.

    `render_qc.evaluate_channel_media_qc` compares mean luma difference between
    frames, which answers "did the pixels change" -- and a slow camera push over
    a single still changes a great many pixels. Measured on a 15-second clip of
    one still with only a Ken Burns push:

        interframe_motion 2.921 (floor 0.75)   scene_diversity 13.254 (floor 1.2)
        depth_contrast   50.141 (floor 10)     -> PASS

    A single picture cleared every gate. That is the failure the owner keeps
    calling ghatiya, and it is why this asks a different question: sample the
    runtime, shrink each frame to 8x8 greyscale (which discards exactly what a
    camera move changes and keeps the coarse shape that identifies the picture),
    and count pictures that differ from each other by more than a push can
    account for.

    Measured on the same two files: the zoomed still -> 1 distinct picture,
    a real 449s episode -> 7. The guard is checked in both directions before
    it is trusted.
    """
    import subprocess

    ffmpeg_fn = getattr(render_qc, "_ffmpeg_bin", None)
    ffmpeg = ffmpeg_fn() if callable(ffmpeg_fn) else None
    if not ffmpeg or not Path(video_path).is_file():
        return {"ok": None, "reason": "ffmpeg_unavailable"}

    try:
        err = subprocess.run(
            [ffmpeg, "-i", str(video_path)], capture_output=True, text=True, timeout=60
        ).stderr
        match = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err or "")
        if not match:
            return {"ok": None, "reason": "duration_unreadable"}
        duration = int(match.group(1)) * 3600 + int(match.group(2)) * 60 + float(match.group(3))
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"ok": None, "reason": "duration_unreadable"}
    if duration <= 0:
        return {"ok": None, "reason": "duration_unreadable"}

    size = 8
    cells = size * size
    frames: list[list[int]] = []
    for index in range(samples):
        ts = duration * 0.05 + (duration * 0.90) * index / max(samples - 1, 1)
        try:
            proc = subprocess.run(
                [ffmpeg, "-ss", f"{ts:.3f}", "-i", str(video_path), "-frames:v", "1",
                 "-vf", f"scale={size}:{size}:flags=area,format=gray",
                 "-f", "rawvideo", "-"],
                capture_output=True, timeout=60,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        frame = proc.stdout[:cells]
        if len(frame) == cells:
            frames.append(list(frame))

    if not frames:
        return {"ok": None, "reason": "no_frames_sampled"}

    # Compare against the last *distinct* picture, not the previous sample:
    # otherwise a slow drift accumulates and counts as new on every step, which
    # is exactly how a zoom passes for motion.
    threshold = 26.0
    distinct_frames: list[list[int]] = [frames[0]]
    for frame in frames[1:]:
        closest = min(
            sum(abs(a - b) for a, b in zip(frame, known)) / cells
            for known in distinct_frames
        )
        if closest > threshold:
            distinct_frames.append(frame)

    return {
        "ok": True,
        "sampled": len(frames),
        "distinct_pictures": len(distinct_frames),
        "distinct_ratio": round(len(distinct_frames) / len(frames), 3),
        "duration_seconds": round(duration, 3),
    }

from scripts import empire_premium_grade_gate as premium_gate  # noqa: E402
from scripts import viseme_timing_engine as viseme_engine  # noqa: E402

DEFAULT_EPISODE = "tb-s01e01"
EPISODES_ROOT = ROOT / "toonbaazi" / "production" / "episodes"
DEFAULT_WIDTH = 1920
DEFAULT_HEIGHT = 1080
DEFAULT_FPS = 24
SAMPLE_CLIP_MAX_SECONDS = 35
FULL_EPISODE_TARGET_MIN_SECONDS = 420.0
FULL_EPISODE_TARGET_MAX_SECONDS = 480.0
FULL_EPISODE_TARGET_SECONDS = 450.0
FULL_EPISODE_MIN_CUTS = 100
VALID_ENGINES = ("auto", "rig2d", "blender3d", "blender_rig", "keyframes")

# Consistent Hindi neural voice profiles (distinct pitch/pace per character + Prabhat alt)
# used ONLY when locked Chatterbox voice-cues/{cue_id}.wav are not present yet.
REHEARSAL_VOICE_PROFILES: dict[str, dict[str, Any]] = {
    "ROCKY": {"voice": "hi-IN-MadhurNeural", "alt_voice": "en-IN-PrabhatNeural", "rate": "+3%", "pitch": "-5Hz"},
    "GOLU": {"voice": "hi-IN-MadhurNeural", "alt_voice": "en-IN-PrabhatNeural", "rate": "+8%", "pitch": "+8Hz"},
    "KHATTRI": {"voice": "hi-IN-MadhurNeural", "alt_voice": "en-IN-PrabhatNeural", "rate": "-6%", "pitch": "-12Hz"},
    "PROFESSOR": {"voice": "hi-IN-MadhurNeural", "alt_voice": "en-IN-PrabhatNeural", "rate": "-3%", "pitch": "+1Hz"},
}
REHEARSAL_VOICES: dict[str, str] = {
    k: str(v["voice"]) for k, v in REHEARSAL_VOICE_PROFILES.items()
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


def _rel_str(path: Path) -> str:
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(ROOT.resolve()))
    except ValueError:
        return str(path)


def build_render_plan(
    episode_dir: Path,
    *,
    sample_clip: bool = False,
    sample_seconds: int = SAMPLE_CLIP_MAX_SECONDS,
) -> dict[str, Any]:
    ep_dir = episode_dir.resolve()
    plan_doc = _load_json(ep_dir / "active-animatic-plan.json")
    cues_path = ep_dir / "active-dialogue-cues.json"
    cues_doc = _load_json(cues_path) if cues_path.is_file() else {}
    cue_map = {str(c.get("id")): c for c in (cues_doc.get("cues") or []) if c.get("id")}

    sel_path = ep_dir / "generated-concepts" / "char-trio-v4-owner-selection.json"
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

    # Per-shot keyframes that already exist on disk are used even when no owner
    # selection file names them. Every one of the 42 shots had a matching
    # EP01_<SHOT>_KEYFRAME.png sitting unused, so the whole plan collapsed onto the
    # single fallback still and the episode read as one frozen image with moving
    # audio. Only a file that really exists and really matches the shot id is
    # used: absence still falls back, and nothing is invented.
    concepts_dir = ep_dir / "generated-concepts"
    if concepts_dir.is_dir():
        for sid in (str(shot.get("id") or "") for shot in (plan_doc.get("shots") or [])):
            if not sid or sid in keyframe_by_shot:
                continue
            candidate = concepts_dir / f"EP01_{sid.replace('-', '_')}_KEYFRAME.png"
            if candidate.is_file() and candidate.stat().st_size > 0:
                keyframe_by_shot[sid] = _rel_str(candidate)

    title_card_rel = ((selection.get("selected_branding") or {}).get("ep01_title_card") or {}).get("path")
    samples_dir = ep_dir / "table-read-samples"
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
                audio_sample_rel = _rel_str(sample_mp3)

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

    srt_path = ep_dir / "active-subtitles.srt"
    return {
        "schema": "CH2_VIDEO_ASSEMBLER_PLAN_V3",
        "episode": str(plan_doc.get("episode") or ep_dir.name),
        "sample_clip_mode": sample_clip,
        "resolution": f"{DEFAULT_WIDTH}x{DEFAULT_HEIGHT}",
        "fps": DEFAULT_FPS,
        "total_duration_seconds": total_dur,
        "shot_count": len(entries),
        "quality_tier": "10X_POLISHED_V5_CINEMA_CONTINUOUS",
        "owner_keyframe_hits": sum(1 for e in entries if e["owner_selected_keyframe"]),
        "audio_sample_hits": sum(1 for e in entries if e["audio_sample"]),
        "subtitle_srt": _rel_str(srt_path) if srt_path.is_file() else None,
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
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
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
    """Render a transparent PNG with a subtle bottom gradient scrim and crisp
    Crunchyroll-style cinema subtitles that never obscure character faces."""
    if not dialogue.strip():
        return None
    try:
        from PIL import Image, ImageDraw, ImageFont  # type: ignore
    except Exception:
        return None

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    scrim_top = int(height * 0.83)
    scrim_h = height - scrim_top
    for row in range(scrim_h):
        alpha = int(155 * ((row / max(1, scrim_h - 1)) ** 1.5))
        draw.line([(0, scrim_top + row), (width, scrim_top + row)], fill=(5, 7, 13, alpha))

    def _load_bold_font(sz: int):
        for cand in (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
            "DejaVuSans-Bold.ttf",
        ):
            try:
                return ImageFont.truetype(cand, sz)
            except Exception:
                continue
        try:
            return ImageFont.load_default(size=sz)
        except TypeError:
            return ImageFont.load_default()

    font_speaker = _load_bold_font(max(20, int(height * 0.021)))
    font_body = _load_bold_font(max(26, int(height * 0.028)))

    speaker_colors = {
        "ROCKY": (255, 209, 102, 255),
        "GOLU": (86, 207, 244, 255),
        "KHATTRI": (255, 169, 48, 255),
        "PROFESSOR": (205, 145, 255, 255),
    }
    spk_key = speaker.strip().upper()
    spk_color = speaker_colors.get(spk_key, (255, 212, 82, 255))

    wrapped = textwrap.fill(dialogue.strip(), width=58)
    lines = wrapped.splitlines()[:3]
    line_step = max(32, int(height * 0.036))
    block_bottom = height - int(height * 0.042)
    first_y = block_bottom - len(lines) * line_step

    if spk_key and spk_key != "TOONBAAZI EP01":
        draw.text(
            (width // 2, first_y - max(26, int(height * 0.027))),
            spk_key,
            fill=spk_color,
            font=font_speaker,
            anchor="mm",
            stroke_width=3,
            stroke_fill=(8, 10, 16, 240),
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


def _render_atmosphere_tile_png(
    dst_img: Path,
    mode: str,
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
) -> Path | None:
    """Create a tiling vertical overlay (monsoon rain streaks for S01, or warm
    subtle cafe dust/steam bokeh for S02+) scrolled smoothly across frames."""
    try:
        from PIL import Image, ImageDraw  # type: ignore
    except Exception:
        return None

    tile_h = height * 2
    layer = Image.new("RGBA", (width, tile_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    rng = random.Random(20261205 if mode == "rain" else 20261206)

    if mode == "rain":
        for _ in range(210):
            x = rng.randint(0, width - 1)
            y = rng.randint(0, tile_h - 1)
            length = rng.randint(28, 72)
            dx = -int(length * 0.22)
            alpha = rng.randint(24, 62)
            w = 2 if length > 52 else 1
            for dy_off in (0, -tile_h, tile_h):
                draw.line(
                    [(x, y + dy_off), (x + dx, y + length + dy_off)],
                    fill=(195, 222, 255, alpha),
                    width=w,
                )
    else:
        for _ in range(42):
            x = rng.randint(40, width - 40)
            y = rng.randint(40, tile_h - 40)
            r = rng.randint(2, 6)
            alpha = rng.randint(18, 44)
            for dy_off in (0, -tile_h, tile_h):
                draw.ellipse(
                    (x - r, y - r + dy_off, x + r, y + r + dy_off),
                    fill=(255, 214, 145, alpha),
                )

    layer.save(dst_img, format="PNG")
    return dst_img


async def _synthesize_edge_tts(
    text: str,
    voice: str,
    out_mp3: Path,
    *,
    rate: str = "+0%",
    pitch: str = "+0Hz",
) -> bool:
    try:
        import edge_tts  # type: ignore

        comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
        await comm.save(str(out_mp3))
        return out_mp3.is_file() and out_mp3.stat().st_size > 0
    except Exception as exc:
        print(f"[ch2_video_assembler] edge-tts failed ({voice}): {exc}", file=sys.stderr)
        return False


GTTS_SPEAKER_FILTERS: dict[str, str] = {
    "ROCKY": "asetrate=24000*0.86,aresample=48000,atempo=1.18",
    "GOLU": "asetrate=24000*1.04,aresample=48000,atempo=1.06",
    "KHATTRI": "asetrate=24000*0.79,aresample=48000,atempo=1.14",
    "PROFESSOR": "asetrate=24000*0.83,aresample=48000,atempo=1.12",
}


def _synthesize_gtts(text: str, out_mp3: Path, *, lang: str = "hi") -> bool:
    try:
        from gtts import gTTS  # type: ignore

        tts = gTTS(text=text, lang=lang, slow=False)
        tts.save(str(out_mp3))
        return out_mp3.is_file() and out_mp3.stat().st_size > 0
    except Exception as exc:
        print(f"[ch2_video_assembler] gTTS failed: {exc}", file=sys.stderr)
        return False


def _apply_speaker_pitch_filter(audio_mp3: Path, speaker: str) -> None:
    """Give each speaker a distinct vocal pitch/formant on generic gTTS fallback."""
    filt = GTTS_SPEAKER_FILTERS.get(speaker.strip().upper())
    ffmpeg = _ffmpeg_exe()
    if not (filt and ffmpeg and audio_mp3.is_file()):
        return
    tuned = audio_mp3.with_name(f"{audio_mp3.stem}_tuned.mp3")
    proc = subprocess.run(
        [ffmpeg, "-y", "-i", str(audio_mp3), "-af", filt, "-ar", "48000", str(tuned)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0 and tuned.is_file() and tuned.stat().st_size > 0:
        tuned.replace(audio_mp3)


def _prepare_tts_text(dialogue: str) -> str:
    """Normalize punctuation gently so Hindi neural TTS reads Hinglish naturally."""
    txt = dialogue.strip()
    txt = txt.replace("…", ", ").replace("—", ", ")
    return txt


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
    1. voice-cues/{cue_id}.{wav,mp3,m4a} (Chatterbox cloned locked voices)
    2. If rehearsal_tts=True: consistent per-character Hindi neural TTS
       (edge-tts -> gTTS fallback; never silently leaves dialogue mute!)
    3. Otherwise table-read-samples/{cue_id}.mp3 when present.
    """
    voice_cues_dir = episode_dir / "voice-cues"
    for ext in ("wav", "mp3", "m4a"):
        cand = voice_cues_dir / f"{cue_id}.{ext}"
        if cand.is_file() and cand.stat().st_size > 0:
            return cand, False, "voice_cue_locked"

    if rehearsal_tts and dialogue.strip():
        profile = REHEARSAL_VOICE_PROFILES.get(
            speaker.strip().upper(),
            {"voice": "hi-IN-MadhurNeural", "alt_voice": "en-IN-PrabhatNeural", "rate": "+0%", "pitch": "+0Hz"},
        )
        tts_mp3 = tmp_dir / f"tts_{tag}.mp3"
        spoken_text = _prepare_tts_text(dialogue)
        edge_ok = False
        candidate_voices = list(dict.fromkeys([str(profile["voice"]), str(profile.get("alt_voice") or "hi-IN-MadhurNeural")]))
        for v_name in candidate_voices:
            try:
                edge_ok = bool(
                    asyncio.run(
                        _synthesize_edge_tts(
                            spoken_text,
                            v_name,
                            tts_mp3,
                            rate=str(profile["rate"]),
                            pitch=str(profile["pitch"]),
                        )
                    )
                )
            except Exception as exc:
                print(f"[ch2_video_assembler] edge-tts asyncio error ({v_name}): {exc}", file=sys.stderr)
                edge_ok = False
            if edge_ok:
                break
        if edge_ok:
            # Apply clean broadcast EQ & presence when ffmpeg + studio helper are available
            ff = _ffmpeg_exe()
            if ff:
                try:
                    from scripts import empire_studio_assets as studio

                    mastered_wav = tmp_dir / f"tts_{tag}_master.wav"
                    studio._master_voice_file(tts_mp3, mastered_wav, ff)
                    if mastered_wav.is_file() and mastered_wav.stat().st_size > 1024:
                        return mastered_wav, True, "rehearsal_tts_hindi_consistent"
                except Exception:
                    pass
            return tts_mp3, True, "rehearsal_tts_hindi_consistent"
        if _synthesize_gtts(spoken_text, tts_mp3, lang="hi"):
            _apply_speaker_pitch_filter(tts_mp3, speaker)
            return tts_mp3, True, "rehearsal_tts_gtts_fallback"

    sample_mp3 = episode_dir / "table-read-samples" / f"{cue_id}.mp3"
    if sample_mp3.is_file() and sample_mp3.stat().st_size > 0:
        return sample_mp3, False, "table_read_sample"

    return None, False, "silent"


def _master_cue_audio_wav(
    ffmpeg: str,
    src_audio: Path | None,
    dur: float,
    tmp_dir: Path,
    tag: str,
) -> tuple[Path, str, list[dict[str, Any]]]:
    """Normalize cleanly into lossless 48kHz stereo WAV (no per-2s loudnorm
    pumping and no lossy AAC re-concat clicks)."""
    out_wav = tmp_dir / f"aud_{tag}.wav"
    wav_probe = tmp_dir / f"probe_{tag}.wav"

    if src_audio is not None and src_audio.is_file():
        fade_out_st = max(0.0, dur - 0.03)
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(src_audio),
            "-af",
            f"aformat=sample_rates=48000:channel_layouts=stereo,"
            f"apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},"
            f"afade=t=in:st=0:d=0.015,afade=t=out:st={fade_out_st:.3f}:d=0.03",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(out_wav),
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
            "pcm_s16le",
            str(out_wav),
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

    return out_wav, dominant_mouth, mouth_cues


def _ken_burns_filter(
    motion: str,
    frames: int,
    width: int,
    height: int,
    fps: int,
    dur: float,
    *,
    is_first: bool = False,
    is_last: bool = False,
    lightning_flash: bool = False,
) -> str:
    """Silky 4x super-sampled camera motion with ZERO per-cue black fades."""
    n = max(frames - 1, 1)
    ease = f"(0.5-0.5*cos(PI*on/{n}))"
    if motion == "zoom_out_slow":
        z_expr = f"1.07-0.06*{ease}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "pan_right":
        z_expr = "1.05"
        x_expr = f"(iw-iw/zoom)*(0.25+0.50*{ease})"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion == "pan_left":
        z_expr = "1.05"
        x_expr = f"(iw-iw/zoom)*(0.75-0.50*{ease})"
        y_expr = "ih/2-(ih/zoom/2)"
    else:  # zoom_in_slow / balanced center push
        z_expr = f"1.01+0.06*{ease}"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih*0.47-(ih/zoom/2)"

    up_w = width * 4
    up_h = height * 4
    parts = [
        f"scale={up_w}:{up_h}:flags=lanczos:force_original_aspect_ratio=increase",
        f"crop={up_w}:{up_h}",
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={width}x{height}:fps={fps}",
        "eq=contrast=1.03:saturation=1.06",
        "vignette=PI/8",
    ]
    if lightning_flash:
        parts.append("eq=brightness='if(between(t,0.25,0.42),0.20,0)':eval=frame")
    if is_first:
        parts.append("fade=t=in:st=0:d=0.25")
    if is_last:
        fade_out_st = max(0.0, float(dur) - 0.30)
        parts.append(f"fade=t=out:st={fade_out_st:.2f}:d=0.30")
    parts.append("format=yuv420p")
    return ",".join(parts)


def _lighting_mood_for_scene(scene_id: str) -> str:
    sc = (scene_id or "").strip().upper()
    if sc == "S01":
        return "monsoon_noir_lantern"
    if sc in ("S11", "S12", "S13", "S14"):
        return "climax_high_contrast"
    return "warm_cafe_golden"


def _listener_for_speaker(speaker: str, idx: int) -> str:
    spk = (speaker or "").strip().upper()
    if spk == "GOLU":
        return "KHATTRI" if idx % 2 == 0 else "ROCKY"
    if spk == "ROCKY":
        return "GOLU" if idx % 2 == 0 else "KHATTRI"
    if spk == "KHATTRI":
        return "ROCKY" if idx % 2 == 0 else "GOLU"
    return "ROCKY"


def _estimate_spoken_seconds(dialogue: str) -> float:
    words = len(re.findall(r"\S+", dialogue or ""))
    return round(max(1.9, min(7.5, 0.44 * words + 0.65)), 2)


def _calibrate_expanded_durations(
    units: list[dict[str, Any]],
    *,
    target_seconds: float = FULL_EPISODE_TARGET_SECONDS,
    min_total: float = FULL_EPISODE_TARGET_MIN_SECONDS,
    max_total: float = FULL_EPISODE_TARGET_MAX_SECONDS,
) -> list[dict[str, Any]]:
    """Auto-pace non-dialogue establish & reaction cuts so total episode runtime
    stays inside the 7-8 minute (420-480s) canon window without distorting dialogue."""
    fixed_dur = sum(
        float(u["duration_seconds"])
        for u in units
        if u.get("cut_role") in ("title_intro", "speaker_lipsync")
    )
    beat_indices = [
        i
        for i, u in enumerate(units)
        if u.get("cut_role") in ("establish_parallax", "reaction_pause", "visual_action_push")
    ]
    if beat_indices:
        desired_beats_total = max(
            len(beat_indices) * 1.6,
            min(len(beat_indices) * 4.5, target_seconds - fixed_dur),
        )
        per_beat = desired_beats_total / len(beat_indices)
        for bi in beat_indices:
            role = units[bi]["cut_role"]
            # Slightly faster establish (0.92x), slightly held comedic reaction (1.08x)
            mult = 0.92 if role == "establish_parallax" else 1.08
            units[bi]["duration_seconds"] = round(max(1.5, min(4.6, per_beat * mult)), 2)

    total = sum(float(u["duration_seconds"]) for u in units)
    if total < min_total and beat_indices:
        add_each = (min_total - total + 2.0) / len(beat_indices)
        for bi in beat_indices:
            units[bi]["duration_seconds"] = round(float(units[bi]["duration_seconds"]) + add_each, 2)
    elif total > max_total and beat_indices:
        cur_beat_sum = sum(float(units[bi]["duration_seconds"]) for bi in beat_indices)
        target_beat_sum = max(len(beat_indices) * 1.2, max_total - fixed_dur - 2.0)
        scale = target_beat_sum / max(1.0, cur_beat_sum)
        for bi in beat_indices:
            units[bi]["duration_seconds"] = round(max(1.2, float(units[bi]["duration_seconds"]) * scale), 2)
    return units


def plan_expanded_cuts(
    episode_dir: Path,
    *,
    target_seconds: float = FULL_EPISODE_TARGET_SECONDS,
    min_total: float = FULL_EPISODE_TARGET_MIN_SECONDS,
    max_total: float = FULL_EPISODE_TARGET_MAX_SECONDS,
) -> dict[str, Any]:
    """Deterministically expand the 43 base images into 100+ dynamic camera/depth/lighting
    cuts calibrated for a 7-8 minute (420-480s) full animated episode."""
    full_plan = build_render_plan(episode_dir, sample_clip=False)
    units: list[dict[str, Any]] = []
    pan_moves = ("parallax_pan_right", "parallax_pan_left")
    for s_idx, shot in enumerate(full_plan.get("shots") or []):
        sid = str(shot.get("shot_id") or "")
        scene = str(shot.get("scene") or "INTRO")
        mood = _lighting_mood_for_scene(scene)
        depth = {"bg_z": 1.6, "mid_z": 0.0, "fg_table_z": -0.85, "dof_fstop": 4.0}
        if sid == "TITLE-CARD":
            units.append(
                {
                    "shot_id": sid,
                    "scene": scene,
                    "cue_id": "TITLE",
                    "speaker": "TOONBAAZI EP01",
                    "focus_character": "CENTER",
                    "dialogue": "Dost Ka Signal — Kahani Cafe Se!",
                    "image": shot["image"],
                    "cut_role": "title_intro",
                    "camera_shot": "CAM_WIDE",
                    "camera_move": "dolly_push_in",
                    "motion_effect": "zoom_in_slow",
                    "lighting_mood": "monsoon_noir_lantern",
                    "depth_layers": depth,
                    "duration_seconds": 3.5,
                }
            )
            continue

        lines = list(shot.get("dialogue_lines") or [])
        if not lines:
            # Visual storytelling beat (e.g. saucer experiment, phones-face-down, samosa split)
            units.append(
                {
                    "shot_id": sid,
                    "scene": scene,
                    "cue_id": f"{sid}_EST",
                    "base_cue_id": None,
                    "speaker": "TOONBAAZI",
                    "focus_character": "CENTER",
                    "dialogue": "",
                    "image": shot["image"],
                    "cut_role": "establish_parallax",
                    "camera_shot": "CAM_WIDE",
                    "camera_move": pan_moves[s_idx % 2],
                    "motion_effect": "pan_right" if s_idx % 2 == 0 else "pan_left",
                    "lighting_mood": mood,
                    "depth_layers": depth,
                    "duration_seconds": 2.4,
                }
            )
            units.append(
                {
                    "shot_id": sid,
                    "scene": scene,
                    "cue_id": f"{sid}_ACT",
                    "base_cue_id": None,
                    "speaker": "TOONBAAZI",
                    "focus_character": "ROCKY" if s_idx % 2 == 0 else "KHATTRI",
                    "dialogue": "",
                    "image": shot["image"],
                    "cut_role": "visual_action_push",
                    "camera_shot": "CAM_WIDE",
                    "camera_move": "dolly_push_in",
                    "motion_effect": "zoom_in_slow",
                    "lighting_mood": mood,
                    "depth_layers": depth,
                    "duration_seconds": 2.6,
                }
            )
            continue
        for l_idx, line in enumerate(lines):
            cid = str(line.get("cue_id") or f"{sid}-{l_idx}")
            speaker = str(line.get("speaker") or "ROCKY").strip().upper()
            dialogue = str(line.get("dialogue") or "")
            spoken = _estimate_spoken_seconds(dialogue)
            listener = _listener_for_speaker(speaker, len(units))

            # Cut 1: 2.5D establishing parallax drift
            units.append(
                {
                    "shot_id": sid,
                    "scene": scene,
                    "cue_id": f"{cid}_EST",
                    "base_cue_id": cid,
                    "speaker": speaker,
                    "focus_character": "CENTER",
                    "dialogue": "",
                    "image": shot["image"],
                    "cut_role": "establish_parallax",
                    "camera_shot": "CAM_WIDE",
                    "camera_move": pan_moves[(s_idx + l_idx) % 2],
                    "motion_effect": "pan_right" if (s_idx + l_idx) % 2 == 0 else "pan_left",
                    "lighting_mood": mood,
                    "depth_layers": depth,
                    "duration_seconds": 2.4,
                }
            )
            # Cut 2: Tight speaker push-in + voice/lip-sync + rigged jaw/head
            cam_spk = f"CAM_{speaker}" if speaker in ("GOLU", "ROCKY", "KHATTRI") else "CAM_WIDE"
            units.append(
                {
                    "shot_id": sid,
                    "scene": scene,
                    "cue_id": cid,
                    "base_cue_id": cid,
                    "speaker": speaker,
                    "focus_character": speaker,
                    "dialogue": dialogue,
                    "image": shot["image"],
                    "cut_role": "speaker_lipsync",
                    "camera_shot": cam_spk,
                    "camera_move": "dolly_push_in",
                    "motion_effect": "zoom_in_slow",
                    "lighting_mood": mood,
                    "depth_layers": depth,
                    "duration_seconds": round(max(2.1, spoken + 0.45), 2),
                }
            )
            # Cut 3: Listener comedic pause / reaction pull-out
            units.append(
                {
                    "shot_id": sid,
                    "scene": scene,
                    "cue_id": f"{cid}_RXN",
                    "base_cue_id": cid,
                    "speaker": speaker,
                    "focus_character": listener,
                    "dialogue": "",
                    "image": shot["image"],
                    "cut_role": "reaction_pause",
                    "camera_shot": f"CAM_{listener}",
                    "camera_move": "dolly_pull_out",
                    "motion_effect": "zoom_out_slow",
                    "lighting_mood": mood,
                    "depth_layers": depth,
                    "duration_seconds": 2.6,
                }
            )

    _calibrate_expanded_durations(
        units, target_seconds=target_seconds, min_total=min_total, max_total=max_total
    )
    total_dur = round(sum(float(u["duration_seconds"]) for u in units), 2)
    unique_images = {str(u["image"]) for u in units if u.get("image")}
    # Source-image variety, stated as a verdict rather than left for the reader to
    # derive. The counts were already here (base_images_count, cut_count) but
    # nothing said whether the ratio was acceptable, so an episode built from a
    # handful of stills repeated across many cuts looked exactly like a properly
    # varied one in the plan. CH1 shipped that exact failure -- a single image
    # pushed across the frame for whole minutes scoring 100/100, because the
    # premium gate weights presence, not variety.
    #
    # One distinct image per cut is the honest target: every cut shows something
    # the previous cut did not. Below half that, the same picture is carrying most
    # of the runtime, which is what a viewer calls a slideshow.
    cut_count = len(units)
    image_count = len(unique_images)
    images_per_cut = round(image_count / cut_count, 3) if cut_count else 0.0
    return {
        "schema": "CH2_FULL_EPISODE_EXPANDED_FLOW_V1",
        "episode": full_plan["episode"],
        "base_images_count": image_count,
        "cut_count": cut_count,
        "source_variety": {
            "distinct_source_images": image_count,
            "cuts": cut_count,
            "images_per_cut": images_per_cut,
            "reuse_suspected": bool(cut_count > 2 and images_per_cut < 0.5),
        },
        "meets_100_plus_cuts": len(units) >= FULL_EPISODE_MIN_CUTS,
        "total_duration_seconds": total_dur,
        "within_7_to_8_min_target": min_total <= total_dur <= max_total,
        "target_window_seconds": [min_total, max_total],
        "cuts": units,
        "honesty_boundaries": {
            "claims_rendered_mp4": False,
            "authorizes_publish": False,
        },
    }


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
    """Expand blueprint shots into tightly-paced render units:
    - Sample mode: direct snappy per-cue preview capped at `sample_seconds`.
    - Full episode mode: 100+ dynamic multi-beat cuts (establish -> speaker lip-sync ->
      listener reaction pause) calibrated to 7-8 minutes (420-480s).
    """
    units: list[dict[str, Any]] = []
    if not sample_clip:
        expanded = plan_expanded_cuts(episode_dir)
        for idx, cut in enumerate(expanded["cuts"]):
            role = str(cut.get("cut_role") or "")
            cid = str(cut.get("cue_id") or "")
            speaker = str(cut.get("speaker") or "")
            dialogue = str(cut.get("dialogue") or "")
            src_aud: Path | None = None
            is_reh = False
            aud_kind = "ambient_beat"
            dur = float(cut["duration_seconds"])
            if role == "speaker_lipsync":
                tag = f"{idx:03d}_{cid}"
                src_aud, is_reh, aud_kind = _resolve_cue_audio(
                    episode_dir, cid, speaker, dialogue, tmp_dir, tag, rehearsal_tts=rehearsal_tts
                )
                if src_aud is not None:
                    spoken_sec = _probe_audio_seconds(ffmpeg, src_aud)
                    dur = round(max(2.0, spoken_sec + 0.45), 2)
            units.append(
                {
                    **cut,
                    "duration_seconds": dur,
                    "src_audio": src_aud,
                    "rehearsal_tts": is_reh,
                    "audio_kind": aud_kind,
                }
            )
        _calibrate_expanded_durations(units)
        return units

    elapsed = 0.0
    cycle_motions = ("zoom_in_slow", "pan_right", "zoom_out_slow", "pan_left")
    for shot in full_plan.get("shots") or []:
        if shot.get("shot_id") == "TITLE-CARD":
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
                dur = round(max(1.6, spoken_sec + 0.32), 2)
            else:
                dur = min(3.0, float(max(2, int(shot.get("duration_seconds") or 3))))
            if elapsed > 0 and elapsed + dur > sample_seconds + 2.0:
                return units
            motion = cycle_motions[len(units) % len(cycle_motions)]
            units.append(
                {
                    "shot_id": shot["shot_id"],
                    "scene": str(shot.get("scene") or ""),
                    "cue_id": cid,
                    "speaker": speaker,
                    "focus_character": speaker,
                    "cut_role": "speaker_lipsync",
                    "camera_move": "dolly_push_in",
                    "lighting_mood": _lighting_mood_for_scene(str(shot.get("scene") or "")),
                    "dialogue": dialogue,
                    "image": shot["image"],
                    "motion_effect": motion,
                    "duration_seconds": dur,
                    "src_audio": src_aud,
                    "rehearsal_tts": is_reh,
                    "audio_kind": aud_kind,
                }
            )
            elapsed += dur
            if elapsed >= sample_seconds:
                return units
    return units


def _dialogue_cue_source_receipt(unit: dict[str, Any], episode_dir: Path) -> dict[str, Any]:
    """Describe one spoken cue's actual source without moving or rewriting it."""
    source = str(unit.get("audio_kind") or "silent")
    row: dict[str, Any] = {
        "cue_id": str(unit.get("cue_id") or ""),
        "speaker": str(unit.get("speaker") or ""),
        "source": source,
        "rehearsal_tts": unit.get("rehearsal_tts") is True,
        "source_path": None,
        "source_sha256": None,
    }
    audio_path = unit.get("src_audio")
    if source != "voice_cue_locked" or not isinstance(audio_path, Path):
        return row
    voice_dir = episode_dir / "voice-cues"
    try:
        if (
            voice_dir.is_symlink()
            or audio_path.is_symlink()
            or not audio_path.is_file()
            or audio_path.stat().st_size <= 1024
        ):
            row["source"] = "unverified_voice_cue"
            return row
        relative = audio_path.resolve(strict=True).relative_to(episode_dir.resolve(strict=True))
        if (
            len(relative.parts) != 2
            or relative.parts[0] != "voice-cues"
            or relative.name not in {
                f"{row['cue_id']}.wav",
                f"{row['cue_id']}.mp3",
                f"{row['cue_id']}.m4a",
            }
        ):
            row["source"] = "unverified_voice_cue"
            return row
        row["source_path"] = relative.as_posix()
        row["source_sha256"] = render_qc._sha256_file(audio_path)
    except (OSError, RuntimeError, ValueError):
        row["source"] = "unverified_voice_cue"
    return row


def _can_use_rig2d() -> bool:
    try:
        import PIL  # noqa: F401
        return True
    except Exception:
        return False


def resolve_animation_engine(requested: str = "auto") -> str:
    req = (requested or "auto").strip().lower()
    if req in ("blender3d", "blender_rig"):
        return req if rig3d_engine.detect_blender_exe() else ("rig2d" if _can_use_rig2d() else "keyframes")
    if req == "rig2d":
        return "rig2d" if _can_use_rig2d() else "keyframes"
    if req == "keyframes":
        return "keyframes"
    # auto: prefer 3D Blender when explicitly opted-in via env + installed; else true 2D rig engine
    import os
    if os.environ.get("CH2_PREFER_BLENDER3D") == "1" and rig3d_engine.detect_blender_exe():
        return "blender3d"
    return "rig2d" if _can_use_rig2d() else "keyframes"


def render_mp4(
    episode_dir: Path,
    out_path: Path,
    *,
    sample_clip: bool = False,
    sample_seconds: int = SAMPLE_CLIP_MAX_SECONDS,
    rehearsal_tts: bool = False,
    engine: str = "auto",
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fps: int = DEFAULT_FPS,
) -> dict[str, Any]:
    ep_dir = episode_dir.resolve()
    active_engine = resolve_animation_engine(engine)
    plan = build_render_plan(ep_dir, sample_clip=sample_clip, sample_seconds=sample_seconds)
    full_plan = build_render_plan(ep_dir, sample_clip=False) if sample_clip else plan
    ffmpeg = _ffmpeg_exe()
    if not ffmpeg:
        return {
            "schema": "CH2_VIDEO_RENDER_RESULT_V3",
            "ok": False,
            "reason": "ffmpeg_binary_not_installed_in_environment",
            "animation_engine": active_engine,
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
    dialogue_cue_sources: list[dict[str, Any]] = []
    engines_used: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        rain_tile = _render_atmosphere_tile_png(
            tmp_dir / "rain_tile.png", "rain", width=width, height=height
        )
        motes_tile = _render_atmosphere_tile_png(
            tmp_dir / "motes_tile.png", "motes", width=width, height=height
        )

        units = _expand_render_units(
            ffmpeg,
            ep_dir,
            full_plan,
            tmp_dir,
            sample_clip=sample_clip,
            sample_seconds=sample_seconds,
            rehearsal_tts=rehearsal_tts,
        )
        video_segments: list[Path] = []
        audio_segments: list[Path] = []
        total_units = len(units)
        total_dur = sum(float(u["duration_seconds"]) for u in units)

        prepared_units: list[tuple[dict[str, Any], Path, list[dict[str, Any]], Path | None]] = []
        for idx, unit in enumerate(units):
            dur = float(unit["duration_seconds"])
            tag = f"{idx:03d}"
            aud_wav, mouth_shape, mouth_cues = _master_cue_audio_wav(
                ffmpeg, unit["src_audio"], dur, tmp_dir, tag
            )
            audio_segments.append(aud_wav)
            rehearsal_tts_used = rehearsal_tts_used or bool(unit["rehearsal_tts"])
            visemes_used.append(mouth_shape)
            voice_sources.append(str(unit["audio_kind"]))
            if unit.get("cut_role") == "speaker_lipsync":
                dialogue_cue_sources.append(_dialogue_cue_source_receipt(unit, ep_dir))
            sub_png = _render_subtitle_overlay_png(
                tmp_dir / f"sub_{idx:03d}.png",
                unit["speaker"],
                unit["dialogue"],
                width=width,
                height=height,
            )
            unit_with_mouth = dict(unit)
            unit_with_mouth["mouth_cues"] = mouth_cues
            prepared_units.append((unit_with_mouth, aud_wav, mouth_cues, sub_png))

        silent_dialogue_cues = [
            str(u.get("cue_id") or "")
            for u, _, _, _ in prepared_units
            if str(u.get("dialogue") or "").strip() and str(u.get("audio_kind") or "") == "silent"
        ]
        if rehearsal_tts and silent_dialogue_cues:
            return {
                "schema": "CH2_VIDEO_RENDER_RESULT_V3",
                "ok": False,
                "reason": f"tts_unavailable_silent_dialogue:{','.join(silent_dialogue_cues[:5])}",
                "silent_dialogue_cues": silent_dialogue_cues,
                "voice_sources": voice_sources,
                "animation_engine": active_engine,
                "plan": plan,
                "honesty_boundaries": {
                    "claims_rendered_mp4": False,
                    "authorizes_publish": False,
                },
            }

        full_video = tmp_dir / "full_video.mp4"
        rendered_full_3d = False
        if active_engine in ("blender3d", "blender_rig"):
            b_mode = "cutout_rig" if active_engine == "blender_rig" else "projection"
            plan_3d = rig3d_engine.build_3d_scene_plan(
                [u for u, _, _, _ in prepared_units], fps=fps, mode=b_mode
            )
            ok_3d, _msg_3d = rig3d_engine.render_3d_video(plan_3d, full_video, tmp_dir=tmp_dir)
            if ok_3d:
                rendered_full_3d = True
                engines_used.append(active_engine)
                # Composite living monsoon rain + crisp dialogue subtitles over Blender 3D render
                overlay_inputs: list[str] = ["-i", str(full_video)]
                overlay_filters: list[str] = []
                last_lbl = "[0:v]"
                ov_idx = 1
                if rain_tile is not None and rain_tile.is_file():
                    overlay_inputs.extend(["-loop", "1", "-i", str(rain_tile)])
                    overlay_filters.append(
                        f"{last_lbl}[{ov_idx}:v]overlay=x=0:y='mod(t*520,{height})-{height}':shortest=1[b3d_rain]"
                    )
                    last_lbl = "[b3d_rain]"
                    ov_idx += 1
                t_cur = 0.0
                for u, _, _, sub_png in prepared_units:
                    u_dur = float(u["duration_seconds"])
                    if sub_png is not None and sub_png.is_file():
                        overlay_inputs.extend(["-loop", "1", "-i", str(sub_png)])
                        nxt = f"[b3d_sub_{ov_idx}]"
                        overlay_filters.append(
                            f"{last_lbl}[{ov_idx}:v]overlay=0:0:enable='between(t,{t_cur:.2f},{t_cur + u_dur:.2f})':shortest=1{nxt}"
                        )
                        last_lbl = nxt
                        ov_idx += 1
                    t_cur += u_dur
                if overlay_filters:
                    comp_3d = tmp_dir / "full_video_3d_comp.mp4"
                    overlay_filters.append(f"{last_lbl}format=yuv420p[b3d_out]")
                    comp_proc = subprocess.run(
                        [
                            ffmpeg,
                            "-y",
                            *overlay_inputs,
                            "-t",
                            f"{max(1.0, total_dur):.3f}",
                            "-filter_complex",
                            ";".join(overlay_filters),
                            "-map",
                            "[b3d_out]",
                            "-an",
                            "-c:v",
                            "libx264",
                            "-crf",
                            "18",
                            "-preset",
                            "veryfast",
                            "-pix_fmt",
                            "yuv420p",
                            str(comp_3d),
                        ],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    if comp_proc.returncode == 0 and comp_3d.is_file():
                        full_video = comp_3d
            else:
                active_engine = "rig2d" if _can_use_rig2d() else "keyframes"

        if not rendered_full_3d:
            for idx, (unit, aud_wav, mouth_cues, sub_png) in enumerate(prepared_units):
                dur = float(unit["duration_seconds"])
                seg_vid = tmp_dir / f"vseg_{idx:03d}.mp4"
                animated_clip = ep_dir / "animated-cues" / f"{unit['cue_id']}.mp4"
                has_neural_clip = animated_clip.is_file() and animated_clip.stat().st_size > 1024
                is_first = idx == 0
                is_last = idx == total_units - 1

                if (
                    active_engine == "rig2d"
                    and not has_neural_clip
                    and str(unit.get("shot_id") or "") != "TITLE-CARD"
                ):
                    ok_rig, err_rig = rig2d_engine.render_rigged_segment(
                        ffmpeg,
                        ep_dir,
                        unit,
                        aud_wav,
                        mouth_cues,
                        sub_png,
                        seg_vid,
                        unit_idx=idx,
                        width=width,
                        height=height,
                        fps=fps,
                        is_first=is_first,
                        is_last=is_last,
                    )
                    if ok_rig:
                        engines_used.append("rig2d")
                        video_segments.append(seg_vid)
                        continue

                src_img = ROOT / unit["image"]
                if not src_img.is_file():
                    return {"ok": False, "reason": f"missing_image:{unit['image']}", "plan": plan}
                frames = max(1, int(round(dur * fps)))
                is_rain = unit["scene"] == "S01"
                is_lightning = unit["shot_id"] == "S01-B"

                if has_neural_clip:
                    engines_used.append("neural_clip")
                    vid_in_flags = ["-stream_loop", "-1", "-i", str(animated_clip)]
                    vf_parts = [
                        f"scale={width}:{height}:force_original_aspect_ratio=increase",
                        f"crop={width}:{height}",
                        f"fps={fps}",
                        "vignette=PI/8",
                    ]
                    if is_first:
                        vf_parts.append("fade=t=in:st=0:d=0.25")
                    if is_last:
                        vf_parts.append(f"fade=t=out:st={max(0.0, dur - 0.30):.2f}:d=0.30")
                    vf_parts.append("format=yuv420p")
                    vf_bg = ",".join(vf_parts)
                else:
                    engines_used.append("keyframes")
                    vid_in_flags = ["-loop", "1", "-i", str(src_img)]
                    vf_bg = _ken_burns_filter(
                        unit["motion_effect"],
                        frames,
                        width,
                        height,
                        fps,
                        dur,
                        is_first=is_first,
                        is_last=is_last,
                        lightning_flash=is_lightning,
                    )

                atmo_tile = rain_tile if is_rain else motes_tile
                inputs = [*vid_in_flags]
                filter_chains = [f"[0:v]{vf_bg}[bg0]"]
                last_label = "[bg0]"
                in_idx = 1

                if atmo_tile is not None and atmo_tile.is_file():
                    inputs.extend(["-loop", "1", "-i", str(atmo_tile)])
                    scroll_px = 520 if is_rain else 45
                    dy_expr = (
                        f"mod(t*{scroll_px},{height})-{height}"
                        if is_rain
                        else f"-mod(t*{scroll_px},{height})"
                    )
                    filter_chains.append(
                        f"{last_label}[{in_idx}:v]overlay=x=0:y='{dy_expr}':shortest=1[bg1]"
                    )
                    last_label = "[bg1]"
                    in_idx += 1

                if sub_png is not None and sub_png.is_file():
                    inputs.extend(["-loop", "1", "-i", str(sub_png)])
                    filter_chains.append(
                        f"{last_label}[{in_idx}:v]overlay=0:0:shortest=1[vout]"
                    )
                    last_label = "[vout]"
                    in_idx += 1

                filter_chains.append(f"{last_label}format=yuv420p[vfinal]")
                cmd = [
                    ffmpeg,
                    "-y",
                    *inputs,
                    "-t",
                    f"{dur:.3f}",
                    "-filter_complex",
                    ";".join(filter_chains),
                    "-map",
                    "[vfinal]",
                    "-an",
                    "-c:v",
                    "libx264",
                    "-crf",
                    "18",
                    "-preset",
                    "medium",
                    "-pix_fmt",
                    "yuv420p",
                    str(seg_vid),
                ]
                proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
                if proc.returncode != 0:
                    return {"ok": False, "reason": f"ffmpeg_segment_failed:{proc.stderr[-300:]}", "plan": plan}
                video_segments.append(seg_vid)

            vconcat_txt = tmp_dir / "vconcat.txt"
            vconcat_txt.write_text(
                "".join(f"file '{p.as_posix()}'\n" for p in video_segments),
                encoding="utf-8",
            )
            v_mux = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(vconcat_txt),
                    "-c:v",
                    "copy",
                    str(full_video),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if v_mux.returncode != 0:
                return {"ok": False, "reason": f"ffmpeg_vconcat_failed:{v_mux.stderr[-300:]}", "plan": plan}

        aconcat_txt = tmp_dir / "aconcat.txt"
        aconcat_txt.write_text(
            "".join(f"file '{p.as_posix()}'\n" for p in audio_segments),
            encoding="utf-8",
        )
        speech_wav = tmp_dir / "speech_full.wav"
        a_mux = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(aconcat_txt),
                "-c:a",
                "pcm_s16le",
                str(speech_wav),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if a_mux.returncode != 0:
            return {"ok": False, "reason": f"ffmpeg_aconcat_failed:{a_mux.stderr[-300:]}", "plan": plan}

        # Mix speech cleanly with soft warm monsoon/cafe pad bed -> single continuous AAC master
        master_cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(full_video),
            "-i",
            str(speech_wav),
            "-f",
            "lavfi",
            "-t",
            f"{max(1.0, total_dur):.3f}",
            "-i",
            f"sine=frequency=146.83:sample_rate=48000",
            "-f",
            "lavfi",
            "-t",
            f"{max(1.0, total_dur):.3f}",
            "-i",
            f"sine=frequency=220.00:sample_rate=48000",
            "-f",
            "lavfi",
            "-t",
            f"{max(1.0, total_dur):.3f}",
            "-i",
            f"anoisesrc=color=pink:amplitude=0.04:sample_rate=48000",
            "-filter_complex",
            "[2:a][3:a]amix=inputs=2:duration=shortest,lowpass=f=320,volume=0.055[pad];"
            "[4:a]lowpass=f=480,highpass=f=90,volume=0.14[rain];"
            "[pad][rain]amix=inputs=2:duration=shortest,aformat=sample_rates=48000:channel_layouts=stereo,"
            "afade=t=in:st=0:d=0.5,afade=t=out:st="
            f"{max(0.5, total_dur - 0.6):.2f}:d=0.6[bed];"
            "[1:a]acompressor=threshold=-18dB:ratio=3:attack=15:release=180,volume=1.15[vox];"
            "[vox][bed]amix=inputs=2:duration=first:weights=1.0 0.25:normalize=0,"
            "loudnorm=I=-14:TP=-1.5:LRA=11[aout]",
            "-map",
            "0:v",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
        proc = subprocess.run(master_cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            return {"ok": False, "reason": f"ffmpeg_master_failed:{proc.stderr[-300:]}", "plan": plan}

    qc_bounds = {"min_duration_sec": 5.0, "max_duration_sec": 60.0} if sample_clip else {}
    qc = render_qc.evaluate_video(out_path, **qc_bounds)
    return {
        "schema": "CH2_VIDEO_RENDER_RESULT_V3",
        "ok": qc.get("ok") is True,
        "output": str(out_path),
        "episode": plan.get("episode"),
        "output_sha256": qc.get("sha256"),
        "dialogue_cues_sha256": render_qc._sha256_file(ep_dir / "active-dialogue-cues.json"),
        "dialogue_cue_count": len(dialogue_cue_sources),
        "dialogue_cue_sources": dialogue_cue_sources,
        "animation_engine": active_engine,
        "engines_used": sorted(set(engines_used)),
        "render_tier": "V6_RIGGED_2D_3D_AUTO_CARTOON",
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
    parser = argparse.ArgumentParser(description="CH2 Toonbaazi rigged 2D/3D cartoon MP4 assembler.")
    parser.add_argument("--episode", default=DEFAULT_EPISODE)
    parser.add_argument("--sample-clip", action="store_true", help="Assemble short sample clip only")
    parser.add_argument("--sample-seconds", type=int, default=SAMPLE_CLIP_MAX_SECONDS, help="Target sample clip duration in seconds")
    parser.add_argument("--fps", type=int, default=DEFAULT_FPS, help="Target render FPS (default 24)")
    parser.add_argument("--rehearsal-tts", action="store_true", help="Use edge-tts rehearsal fallback for unrecorded cues")
    parser.add_argument(
        "--engine",
        default="auto",
        choices=list(VALID_ENGINES),
        help="Animation engine: auto, rig2d, blender3d, blender_rig, or keyframes",
    )
    parser.add_argument("--plan-only", action="store_true", help="Print deterministic render plan without ffmpeg")
    parser.add_argument("--expanded", action="store_true", help="With --plan-only, print 100+ cut 7-8 min expanded episode flow")
    parser.add_argument("--out", type=Path, help="Output MP4 path")
    args = parser.parse_args(argv)

    ep_dir = EPISODES_ROOT / args.episode
    if args.plan_only:
        plan = (
            plan_expanded_cuts(ep_dir)
            if args.expanded
            else build_render_plan(ep_dir, sample_clip=args.sample_clip, sample_seconds=args.sample_seconds)
        )
        print(json.dumps(plan, indent=2))
        return 0

    out = args.out or (
        ROOT
        / "runtime"
        / "ch2-autopilot"
        / "inbox"
        / (f"{args.episode}-sample-clip.mp4" if args.sample_clip else f"{args.episode}.mp4")
    )
    render_report = render_mp4(
        ep_dir,
        out,
        sample_clip=args.sample_clip,
        sample_seconds=args.sample_seconds,
        rehearsal_tts=args.rehearsal_tts,
        engine=args.engine,
        fps=max(8, int(args.fps)),
    )
    res = render_report if isinstance(render_report, dict) else {
        "schema": "CH2_VIDEO_RENDER_RESULT_V3",
        "ok": False,
        "reason": "renderer_report_invalid",
    }
    if res.get("ok") is True:
        if args.sample_clip:
            try:
                sample_qc = render_qc.evaluate_channel_media_qc(
                    out,
                    orientation="landscape",
                    min_duration_sec=5.0,
                    max_duration_sec=60.0,
                )
            except Exception:
                sample_qc = None
            res["sample_technical_qc"] = sample_qc
            if not render_qc.report_is_clean(sample_qc):
                res["ok"] = False
                res["reason"] = "sample_channel_media_qc_failed_or_invalid"
            else:
                # The sample QC above measures pixel change; a camera push over
                # one still maximises it. Count the pictures instead, so a
                # single-image sample cannot look better than a real one.
                variety = _distinct_pictures(out)
                res["sample_scene_variety"] = variety
                if variety.get("ok") is True and variety.get("distinct_pictures", 0) < 2:
                    res["ok"] = False
                    res["reason"] = (
                        "sample_single_picture_video:"
                        f"{variety.get('distinct_pictures')} distinct picture(s) "
                        f"across {variety.get('sampled')} samples"
                    )
        else:
            try:
                from scripts import ch2_daily_autopilot as daily_autopilot

                package_path = ep_dir / "active-selection.json"
                package = json.loads(package_path.read_text(encoding="utf-8"))
                metadata = daily_autopilot.metadata_builder.build_metadata(package)
                premium = daily_autopilot.evaluate_ch2_premium(
                    package_path,
                    out,
                    package,
                    metadata,
                    render_result=res,
                )
            except Exception:
                premium = {
                    "ok": False,
                    "score": 0,
                    "verdict": "PREMIUM_GATE_EVALUATION_FAILED",
                    "failures": ["premium_gate_evaluation_failed"],
                }
            res["premium"] = premium
            if not premium_gate.is_ch2_premium_100(premium):
                res["ok"] = False
                res["reason"] = "CH2 full render blocked: premium gate must score exactly 100/100"
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
