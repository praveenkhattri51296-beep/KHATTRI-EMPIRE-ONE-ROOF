#!/usr/bin/env python3
"""Instagram's real, end-to-end asset render engine: draft -> playable MP4.

Supports two modes while keeping all fail-closed QC contracts intact:
1. `produce_first_post(draft_path, ...)` — preserves the backward-compatible
   contract expected by `tests/test_instagram_asset_render_engine.py` and
   `scripts/instagram_readiness_gate.py`.
2. `render_cinema_reel(draft, out_path, ...)` / `--cinema` — renders a
   high-end 1080x1920 24fps vertical Reel with:
     - Per-shot Edge-TTS neural voiceover + FFmpeg -14 LUFS mastering + subtle
       cinematic sub-pad (with clean fallback if TTS network is unavailable)
     - Optional GPU keyframes (`instagram/production/keyframes/<topic_id>/shot_<n>.png`)
       with smooth Ken Burns zoom/pan, OR rich procedural dark cyber-studio
       visuals (radial glow, perspective grid, drifting bokeh, frosted glass)
     - Real audio-reactive waveform equalizer bars
     - Bold TrueType kinetic headlines + lower-third captions + `-movflags +faststart`
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import math
import os
import subprocess
import sys
import tempfile
import textwrap
import wave
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CHANNEL = "Instagram"
SECONDS_PER_POST = 6.0
DEFAULT_WIDTH = 1080
DEFAULT_HEIGHT = 1920
DEFAULT_FPS = 24
DEFAULT_TTS_VOICE = "en-US-AndrewMultilingualNeural"

THEMES: dict[str, dict[str, tuple[int, int, int]]] = {
    "cyber_gold": {
        "bg_top": (8, 10, 20),
        "bg_bot": (20, 14, 10),
        "accent": (255, 196, 61),
        "accent_soft": (180, 120, 24),
        "card": (14, 17, 28),
    },
    "cobalt_neural": {
        "bg_top": (6, 11, 24),
        "bg_bot": (10, 22, 42),
        "accent": (56, 189, 248),
        "accent_soft": (37, 99, 235),
        "card": (11, 18, 34),
    },
    "crimson_studio": {
        "bg_top": (16, 7, 13),
        "bg_bot": (28, 10, 18),
        "accent": (244, 63, 94),
        "accent_soft": (190, 24, 93),
        "card": (22, 12, 19),
    },
    "emerald_matrix": {
        "bg_top": (5, 14, 12),
        "bg_bot": (8, 26, 20),
        "accent": (16, 185, 129),
        "accent_soft": (5, 150, 105),
        "card": (9, 21, 18),
    },
    "amber_horizon": {
        "bg_top": (15, 10, 6),
        "bg_bot": (28, 17, 8),
        "accent": (245, 158, 11),
        "accent_soft": (217, 119, 6),
        "card": (22, 15, 10),
    },
}

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))


def _load_sibling(name: str):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().with_name(name))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ffmpeg_exe() -> str | None:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _load_font(size: int):
    from PIL import ImageFont

    for candidate in FONT_CANDIDATES:
        if os.path.isfile(candidate):
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _resolve_tts_voice(root: Path) -> str:
    cfg_path = root / "config" / "instagram-voice-identity.json"
    if cfg_path.is_file():
        try:
            doc = json.loads(cfg_path.read_text(encoding="utf-8"))
            v = str(doc.get("tts_engine_cpu_fallback") or "").strip()
            if v:
                return v
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
    return DEFAULT_TTS_VOICE


async def _edge_tts_save(text: str, voice: str, out_mp3: Path) -> None:
    import edge_tts  # type: ignore

    comm = edge_tts.Communicate(text, voice)
    await comm.save(str(out_mp3))


def _wav_duration_seconds(wav_path: Path) -> float:
    with wave.open(str(wav_path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate() or 48000
        return frames / float(rate)


def _generate_ambient_pad_wav(out_wav: Path, duration_s: float, sample_rate: int = 48000) -> None:
    """Create a subtle warm cinematic sub-pad WAV in pure numpy so reels have rich floor audio."""
    import numpy as np

    n = max(1, int(round(duration_s * sample_rate)))
    t = np.linspace(0.0, duration_s, n, endpoint=False, dtype=np.float32)
    # Warm root + fifth harmonic pad with slow breathing LFO
    lfo = 0.72 + 0.28 * np.sin(2.0 * np.pi * 0.22 * t)
    pad = (
        0.55 * np.sin(2.0 * np.pi * 65.41 * t)
        + 0.30 * np.sin(2.0 * np.pi * 98.00 * t)
        + 0.15 * np.sin(2.0 * np.pi * 130.81 * t)
    ) * lfo
    # Gentle fade-in / fade-out
    fade = min(n // 4, int(0.4 * sample_rate))
    if fade > 0:
        pad[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
        pad[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
    pcm = np.clip(pad * 0.065 * 32767.0, -32767, 32767).astype(np.int16)
    stereo = np.column_stack((pcm, pcm)).tobytes()
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(stereo)


def _compute_frame_energies(wav_path: Path, fps: int, total_duration: float) -> list[float]:
    """Compute normalized [0..1] RMS energy per frame from a 16-bit PCM WAV."""
    import numpy as np

    n_frames = max(1, int(round(total_duration * fps)))
    try:
        with wave.open(str(wav_path), "rb") as wf:
            ch = wf.getnchannels()
            rate = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
    except Exception:
        return [0.25] * n_frames

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if ch > 1:
        samples = samples.reshape(-1, ch).mean(axis=1)
    if samples.size == 0:
        return [0.25] * n_frames

    samples_per_frame = max(1, int(rate / fps))
    energies: list[float] = []
    for idx in range(n_frames):
        s0 = idx * samples_per_frame
        s1 = min(samples.size, s0 + samples_per_frame)
        if s0 >= samples.size:
            energies.append(0.1)
            continue
        rms = float(np.sqrt(np.mean(samples[s0:s1] ** 2))) / 9000.0
        energies.append(max(0.08, min(1.0, rms)))
    return energies


def _synthesize_reel_audio(
    shots: list[dict[str, Any]],
    *,
    ffmpeg: str,
    voice: str,
    work_dir: Path,
    default_seconds_per_shot: float = 4.2,
    enable_tts: bool = True,
) -> tuple[Path | None, list[tuple[float, float]], bool]:
    """Synthesize per-shot Edge-TTS audio + normalized stereo mix with ambient pad.

    Returns (mixed_wav_path_or_none, shot_time_windows, used_tts).
    """
    windows: list[tuple[float, float]] = []
    shot_wavs: list[Path] = []
    used_tts = False

    if enable_tts:
        try:
            for idx, shot in enumerate(shots):
                text = str(shot.get("narration") or shot.get("caption") or "").strip()
                if not text:
                    raise RuntimeError("empty_shot_narration")
                mp3_path = work_dir / f"shot_{idx}.mp3"
                raw_wav = work_dir / f"shot_{idx}_raw.wav"
                padded_wav = work_dir / f"shot_{idx}.wav"
                asyncio.run(_edge_tts_save(text, voice, mp3_path))
                if not mp3_path.is_file() or mp3_path.stat().st_size == 0:
                    raise RuntimeError("empty_tts_output")
                subprocess.run(
                    [ffmpeg, "-y", "-i", str(mp3_path), "-ar", "48000", "-ac", "2", str(raw_wav)],
                    check=True,
                    capture_output=True,
                )
                # Add crisp 0.30s breathing room at end of each beat
                subprocess.run(
                    [
                        ffmpeg, "-y", "-i", str(raw_wav),
                        "-af", "apad=pad_dur=0.30",
                        "-ar", "48000", "-ac", "2", str(padded_wav),
                    ],
                    check=True,
                    capture_output=True,
                )
                shot_wavs.append(padded_wav)
            used_tts = True
        except Exception:
            shot_wavs = []
            used_tts = False

    if used_tts and shot_wavs:
        cursor = 0.0
        concat_txt = work_dir / "concat.txt"
        lines: list[str] = []
        for w in shot_wavs:
            dur = max(1.8, _wav_duration_seconds(w))
            windows.append((cursor, cursor + dur))
            cursor += dur
            lines.append(f"file '{w.as_posix()}'")
        concat_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

        voice_wav = work_dir / "voice_joined.wav"
        pad_wav = work_dir / "ambient_pad.wav"
        final_wav = work_dir / "final_master.wav"
        subprocess.run(
            [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(voice_wav)],
            check=True,
            capture_output=True,
        )
        total_dur = max(cursor, 2.0)
        _generate_ambient_pad_wav(pad_wav, total_dur)
        subprocess.run(
            [
                ffmpeg, "-y",
                "-i", str(voice_wav),
                "-i", str(pad_wav),
                "-filter_complex",
                "[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[v];[v][1:a]amix=inputs=2:duration=first:weights=1 0.35[m]",
                "-map", "[m]", "-ar", "48000", "-ac", "2", str(final_wav),
            ],
            check=True,
            capture_output=True,
        )
        return final_wav, windows, True

    # Offline / fallback timing + gentle ambient pad
    cursor = 0.0
    for _ in shots:
        windows.append((cursor, cursor + default_seconds_per_shot))
        cursor += default_seconds_per_shot
    pad_wav = work_dir / "fallback_pad.wav"
    _generate_ambient_pad_wav(pad_wav, max(cursor, 1.0))
    return pad_wav, windows, False


def _load_keyframe_image(root: Path, topic_id: str | None, shot_index: int, shot_id: Any):
    from PIL import Image

    if not topic_id:
        return None
    kf_dir = root / "instagram" / "production" / "keyframes" / topic_id
    if not kf_dir.is_dir():
        return None
    for name in (f"shot_{shot_id}.png", f"shot_{shot_index + 1}.png", f"shot_{shot_index + 1}.jpg"):
        p = kf_dir / name
        if p.is_file():
            try:
                return Image.open(p).convert("RGB")
            except Exception:
                return None
    return None


def _render_cinema_frame(
    *,
    width: int,
    height: int,
    theme_name: str,
    shot_index: int,
    shot_total: int,
    shot_progress: float,
    global_progress: float,
    on_screen: str,
    caption: str,
    beat_label: str,
    energy: float,
    keyframe_img: Any = None,
    brand_tag: str = "DISCLOSED AI STUDIO",
    fonts: dict[str, Any] | None = None,
) -> bytes:
    """Render one 1080x1920 RGB24 cinema Reel frame."""
    from PIL import Image, ImageDraw

    theme = THEMES.get(theme_name, THEMES["cyber_gold"])
    accent = theme["accent"]
    accent_soft = theme["accent_soft"]
    bg_top = theme["bg_top"]
    bg_bot = theme["bg_bot"]
    card_col = theme["card"]

    if fonts is None:
        fonts = {
            "badge": _load_font(max(12, int(height * 0.017))),
            "headline": _load_font(max(18, int(height * 0.044))),
            "caption": _load_font(max(14, int(height * 0.026))),
            "meta": _load_font(max(11, int(height * 0.016))),
        }

    # 1. Background layer: either GPU keyframe w/ Ken Burns zoom or procedural Cyber Studio
    if keyframe_img is not None:
        zoom = 1.0 + 0.08 * max(0.0, min(1.0, shot_progress))
        kw, kh = keyframe_img.size
        crop_w = int(kw / zoom)
        crop_h = int(kh / zoom)
        pan_x = int(((kw - crop_w) * 0.5) * (0.6 + 0.4 * math.sin(shot_index + shot_progress * 2.0)))
        pan_y = max(0, (kh - crop_h) // 2)
        cropped = keyframe_img.crop((pan_x, pan_y, pan_x + crop_w, pan_y + crop_h))
        img = cropped.resize((width, height), Image.Resampling.BICUBIC)
        draw = ImageDraw.Draw(img, "RGBA")
        # Dark gradient scrim so typography stays razor-sharp
        draw.rectangle((0, 0, width, int(height * 0.24)), fill=(bg_top[0], bg_top[1], bg_top[2], 150))
        draw.rectangle((0, int(height * 0.52), width, height), fill=(bg_top[0], bg_top[1], bg_top[2], 205))
    else:
        img = Image.new("RGB", (width, height), bg_top)
        draw = ImageDraw.Draw(img, "RGBA")
        steps = min(height, 64)
        for step in range(steps):
            t = step / max(steps - 1, 1)
            col = tuple(int(bg_top[c] + (bg_bot[c] - bg_top[c]) * t) for c in range(3))
            y0 = int(step * height / steps)
            y1 = int((step + 1) * height / steps) + 1
            draw.rectangle((0, y0, width, y1), fill=col)

        # Subtle perspective horizon grid
        grid_col = (accent[0], accent[1], accent[2], 26)
        horizon_y = int(height * 0.56)
        for gy in range(horizon_y, height, max(24, height // 24)):
            draw.line((0, gy, width, gy), fill=grid_col, width=1)
        cx_vanish = width // 2
        for k in range(-5, 6):
            bx = cx_vanish + int(k * width * 0.24)
            draw.line((cx_vanish, horizon_y - int(height * 0.14), bx, height), fill=grid_col, width=1)

        # Concentric soft ambient glow
        gx, gy = width // 2, int(height * 0.38)
        for ring in range(6, 0, -1):
            r = int(min(width, height) * 0.08 * ring * (0.95 + 0.08 * energy))
            alpha = max(6, 28 - ring * 3)
            draw.ellipse((gx - r, gy - r, gx + r, gy + r), fill=(accent_soft[0], accent_soft[1], accent_soft[2], alpha))

        # Drifting bokeh particles
        for p_idx in range(10):
            phase = p_idx * 0.77 + shot_index * 1.1 + shot_progress * 2.2
            px = int((0.1 + 0.8 * ((math.sin(phase * 1.3) + 1.0) * 0.5)) * width)
            py = int((0.12 + 0.72 * ((math.cos(phase * 0.9) + 1.0) * 0.5)) * height)
            pr = max(3, int(min(width, height) * (0.006 + 0.004 * (p_idx % 3))))
            draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=(accent[0], accent[1], accent[2], 42))

    # 2. Top glowing progress bar
    bar_h = max(6, height // 160)
    draw.rectangle((0, 0, width, bar_h), fill=(255, 255, 255, 35))
    fill_w = max(4, int(width * max(0.02, min(1.0, global_progress))))
    draw.rectangle((0, 0, fill_w, bar_h), fill=(accent[0], accent[1], accent[2], 255))

    # 3. Top disclosed-AI studio pill badge
    pad_x = max(16, int(width * 0.065))
    badge_y = max(24, int(height * 0.045))
    badge_txt = f"●  {brand_tag.upper()}"
    badge_w = min(width - 2 * pad_x, max(180, int(width * 0.56)))
    badge_h = max(24, int(height * 0.032))
    draw.rounded_rectangle(
        (pad_x, badge_y, pad_x + badge_w, badge_y + badge_h),
        radius=badge_h // 2,
        fill=(card_col[0], card_col[1], card_col[2], 215),
        outline=(accent[0], accent[1], accent[2], 140),
        width=max(1, width // 540),
    )
    draw.text(
        (pad_x + max(10, int(width * 0.025)), badge_y + max(4, int(badge_h * 0.22))),
        badge_txt,
        fill=(accent[0], accent[1], accent[2], 255),
        font=fonts["badge"],
    )

    # 4. Frosted center showcase card + Hormozi bold kinetic headline
    card_top = int(height * 0.26)
    card_bot = int(height * 0.55)
    draw.rounded_rectangle(
        (pad_x, card_top, width - pad_x, card_bot),
        radius=max(14, int(width * 0.032)),
        fill=(card_col[0], card_col[1], card_col[2], 185 if keyframe_img is not None else 210),
        outline=(accent[0], accent[1], accent[2], 175),
        width=max(2, width // 360),
    )

    # Beat tag inside card
    beat_txt = f"STEP {shot_index + 1}/{shot_total}  •  {beat_label.upper()}"
    draw.text(
        (pad_x + int(width * 0.045), card_top + int(height * 0.022)),
        beat_txt,
        fill=(accent[0], accent[1], accent[2], 235),
        font=fonts["meta"],
    )

    # Bold kinetic headline wrapped cleanly with drop shadow
    headline_str = (on_screen or caption or "").strip().upper()[:84]
    headline_lines = textwrap.wrap(headline_str, width=16) or [headline_str]
    hl_y = card_top + int(height * 0.068)
    line_step = max(24, int(height * 0.052))
    shadow_off = max(2, width // 280)
    for line in headline_lines[:4]:
        draw.text((pad_x + int(width * 0.045) + shadow_off, hl_y + shadow_off), line, fill=(0, 0, 0, 220), font=fonts["headline"])
        draw.text((pad_x + int(width * 0.045), hl_y), line, fill=(250, 251, 255, 255), font=fonts["headline"])
        hl_y += line_step

    # 5. Live audio-reactive equalizer waveform bars
    eq_y_center = int(height * 0.625)
    n_bars = 24
    bar_area_w = width - 2 * pad_x
    step_w = bar_area_w / n_bars
    bar_w = max(4, int(step_w * 0.56))
    max_bar_h = max(18, int(height * 0.055))
    for b in range(n_bars):
        # Bell curve + harmonic motion driven by real audio RMS energy
        env = math.sin(math.pi * (b + 0.5) / n_bars)
        wave_mod = 0.45 + 0.55 * abs(math.sin(shot_progress * 14.0 + b * 0.65))
        bh = max(max(4, height // 240), int(max_bar_h * env * (0.28 + 0.72 * energy) * wave_mod))
        bx = int(pad_x + b * step_w + (step_w - bar_w) * 0.5)
        draw.rounded_rectangle(
            (bx, eq_y_center - bh, bx + bar_w, eq_y_center + bh),
            radius=max(2, bar_w // 2),
            fill=(accent[0], accent[1], accent[2], 230),
        )

    # 6. Lower-third crisp subtitle pill
    sub_top = int(height * 0.695)
    sub_bot = int(height * 0.865)
    draw.rounded_rectangle(
        (pad_x, sub_top, width - pad_x, sub_bot),
        radius=max(12, int(width * 0.025)),
        fill=(10, 12, 20, 220),
        outline=(255, 255, 255, 45),
        width=max(1, width // 540),
    )
    cap_wrapped = textwrap.fill((caption or "").strip()[:180], width=30)
    draw.text(
        (pad_x + int(width * 0.042), sub_top + int(height * 0.028)),
        cap_wrapped,
        fill=(242, 245, 252, 255),
        font=fonts["caption"],
    )

    return img.convert("RGB").tobytes()


def render_cinema_reel(
    draft: dict[str, Any],
    out_path: Path,
    *,
    root: Path = ROOT,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fps: int = DEFAULT_FPS,
    enable_tts: bool = True,
    seconds_per_shot: float = 4.2,
) -> dict[str, Any]:
    """Render a multi-shot 9:16 Cinema Reel MP4 with neural voiceover + kinetic visuals."""
    ffmpeg = _ffmpeg_exe()
    if not ffmpeg:
        return {"ok": False, "reason": "ffmpeg_unavailable"}

    shots = draft.get("shots")
    if not isinstance(shots, list) or not shots:
        caption = str(draft.get("caption") or "AI Visual Story").strip()
        shots = [
            {
                "shot_id": 1,
                "beat": "story",
                "on_screen": str(draft.get("title") or "AI VISUAL DESK"),
                "caption": caption,
                "narration": caption,
            }
        ]

    topic_id = str(draft.get("topic_id") or "")
    theme_name = str(draft.get("visual_theme") or "cyber_gold")
    voice = _resolve_tts_voice(root)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        work_dir = Path(tmp)
        audio_wav, windows, used_tts = _synthesize_reel_audio(
            shots,
            ffmpeg=ffmpeg,
            voice=voice,
            work_dir=work_dir,
            default_seconds_per_shot=seconds_per_shot,
            enable_tts=enable_tts,
        )
        total_duration = max(windows[-1][1] if windows else 1.0, 1.0)
        energies = _compute_frame_energies(audio_wav, fps, total_duration) if audio_wav else []
        n_frames = max(1, int(round(total_duration * fps)))

        keyframes = [
            _load_keyframe_image(root, topic_id, idx, shot.get("shot_id", idx + 1))
            for idx, shot in enumerate(shots)
        ]
        fonts = {
            "badge": _load_font(max(12, int(height * 0.017))),
            "headline": _load_font(max(18, int(height * 0.044))),
            "caption": _load_font(max(14, int(height * 0.026))),
            "meta": _load_font(max(11, int(height * 0.016))),
        }

        cmd = [
            ffmpeg, "-y",
            "-f", "rawvideo", "-pixel_format", "rgb24",
            "-video_size", f"{width}x{height}", "-framerate", str(fps),
            "-i", "-",
        ]
        if audio_wav is not None and audio_wav.is_file():
            cmd += ["-i", str(audio_wav)]
        cmd += [
            "-c:v", "libx264", "-crf", "19", "-preset", "medium", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
        ]
        if audio_wav is not None and audio_wav.is_file():
            cmd += ["-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "192k", "-shortest"]
        cmd += [str(out_path)]

        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        frames_written = 0
        try:
            for i in range(n_frames):
                t = i / fps
                s_idx = len(windows) - 1
                for idx, (t0, t1) in enumerate(windows):
                    if t < t1:
                        s_idx = idx
                        break
                t0, t1 = windows[s_idx]
                s_prog = (t - t0) / max(t1 - t0, 0.01)
                g_prog = t / max(total_duration, 0.01)
                shot = shots[s_idx] if isinstance(shots[s_idx], dict) else {}
                frame = _render_cinema_frame(
                    width=width,
                    height=height,
                    theme_name=theme_name,
                    shot_index=s_idx,
                    shot_total=len(shots),
                    shot_progress=s_prog,
                    global_progress=g_prog,
                    on_screen=str(shot.get("on_screen") or shot.get("caption") or ""),
                    caption=str(shot.get("caption") or ""),
                    beat_label=str(shot.get("beat") or "beat"),
                    energy=energies[i] if i < len(energies) else 0.3,
                    keyframe_img=keyframes[s_idx] if s_idx < len(keyframes) else None,
                    fonts=fonts,
                )
                try:
                    proc.stdin.write(frame)
                except BrokenPipeError:
                    break
                frames_written += 1
            try:
                proc.stdin.close()
            except (BrokenPipeError, OSError):
                pass
            err = proc.stderr.read()
            proc.wait(timeout=180)
        except subprocess.TimeoutExpired:
            proc.kill()
            return {"ok": False, "reason": "ffmpeg_timeout"}

    if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
        return {"ok": False, "reason": "ffmpeg_encode_failed", "stderr_tail": err.decode("utf-8", "replace")[-800:]}

    return {
        "ok": True,
        "video_path": str(out_path),
        "bytes": out_path.stat().st_size,
        "frames": frames_written,
        "fps": fps,
        "duration_seconds": round(total_duration, 3),
        "used_tts": used_tts,
        "tts_voice": voice if used_tts else None,
        "used_gpu_keyframes": any(k is not None for k in keyframes),
        "theme": theme_name,
    }


def produce_first_post(
    draft_path: Path,
    *,
    root: Path = ROOT,
    seconds_per_post: float = SECONDS_PER_POST,
) -> dict[str, Any]:
    """Load an Instagram draft, re-check QC, render only if QC passes, and
    only then write instagram/production/first-post-manifest.json.
    """
    draft_path = Path(draft_path)
    try:
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"ok": False, "reason": f"unreadable_draft:{type(exc).__name__}"}

    quality_gate = _load_sibling("instagram_quality_gate.py")
    qc = quality_gate.evaluate_asset(draft)
    if not qc.get("ok"):
        return {
            "ok": False,
            "reason": "qc_failed",
            "qc_failures": qc.get("failures", []),
            "manifest_written": False,
        }

    render_engine = _load_sibling("ch3_asset_render_engine.py")
    slot_id = draft.get("slot_id", "IG-ASSET")
    shot_draft = {
        "slot_id": slot_id,
        "shots": [{"shot_id": 1, "beat": "post", "caption": draft.get("caption", "")}],
    }
    out_video = root / "instagram" / "production" / "rendered" / f"{slot_id}.mp4"
    render = render_engine.render_shots_video(shot_draft, out_video, seconds_per_shot=seconds_per_post)
    if not render.get("ok"):
        return {"ok": False, "reason": "render_failed", "render_error": render, "manifest_written": False}

    rendered_path = Path(render["video_path"])
    manifest = {
        "schema": "INSTAGRAM_FIRST_POST_MANIFEST_V1",
        "post_id": slot_id,
        "produced_by": "instagram_asset_render_engine_v1",
        "qc_state": "pass",
        "qc_failures": [],
        "video_path": str(rendered_path.relative_to(root)) if rendered_path.is_absolute() else str(rendered_path),
        "duration_seconds": render["duration_seconds"],
        "disclosed_as_ai": draft.get("disclosed_as_ai"),
        "caption": draft.get("caption"),
        "source_draft": str(draft_path.relative_to(root)) if draft_path.is_absolute() else str(draft_path),
    }
    manifest_path = root / "instagram" / "production" / "first-post-manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    return {"ok": True, "manifest_written": True, "manifest_path": str(manifest_path), "render": render}


def produce_cinema_post(
    draft_path: Path,
    *,
    out_video: Path | None = None,
    root: Path = ROOT,
    enable_tts: bool = True,
) -> dict[str, Any]:
    """QC-gated Cinema Reel render for daily production drafts."""
    draft_path = Path(draft_path)
    try:
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"ok": False, "reason": f"unreadable_draft:{type(exc).__name__}"}

    quality_gate = _load_sibling("instagram_quality_gate.py")
    qc = quality_gate.evaluate_asset(draft)
    if not qc.get("ok"):
        return {"ok": False, "reason": "qc_failed", "qc_failures": qc.get("failures", [])}

    slot_id = str(draft.get("slot_id") or "IG-DAILY-LATEST")
    target = out_video or (root / "instagram" / "production" / "rendered" / f"{slot_id}.mp4")
    render = render_cinema_reel(draft, target, root=root, enable_tts=enable_tts)
    if not render.get("ok"):
        return {"ok": False, "reason": "render_failed", "render_error": render}
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(
            f"::notice::IG cinema rendered slot={slot_id} topic={draft.get('topic_id')} "
            f"bytes={render.get('bytes')} dur={render.get('duration_seconds')}s "
            f"tts={render.get('used_tts')} theme={render.get('theme')}",
            file=sys.stderr,
        )
    return {"ok": True, "slot_id": slot_id, "topic_id": draft.get("topic_id"), "render": render}


def main(argv: list[str] | None = None) -> int:
    raw_argv = sys.argv[1:] if argv is None else argv
    # Preserve simple positional invocation tested by TestCLI
    if not raw_argv or (len(raw_argv) == 1 and not raw_argv[0].startswith("-")):
        draft_path = ROOT / "instagram" / "production" / "drafts" / "IG-DRAFT-001.json" if not raw_argv else Path(raw_argv[0])
        result = produce_first_post(draft_path)
        print(json.dumps(result, indent=2))
        return 0 if result.get("ok") else 1

    parser = argparse.ArgumentParser(description="Instagram Reel asset render engine")
    parser.add_argument("draft_path", nargs="?", default=str(ROOT / "instagram" / "production" / "drafts" / "IG-DRAFT-001.json"))
    parser.add_argument("--cinema", action="store_true", help="Render 24fps Cinema Reel with TTS voiceover")
    parser.add_argument("--out", default=None, help="Output MP4 path (for --cinema)")
    parser.add_argument("--no-tts", action="store_true", help="Disable Edge-TTS (ambient pad fallback)")
    args = parser.parse_args(raw_argv)

    if args.cinema:
        res = produce_cinema_post(
            Path(args.draft_path),
            out_video=Path(args.out) if args.out else None,
            enable_tts=not args.no_tts,
        )
    else:
        res = produce_first_post(Path(args.draft_path))
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
