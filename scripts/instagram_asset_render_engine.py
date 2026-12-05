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


IG_DIRECTOR_MODES = ("editorial_split", "keynote_spotlight", "obsidian_prism")


def _generate_ambient_pad_wav(
    out_wav: Path,
    duration_s: float,
    sample_rate: int = 48000,
    cut_times: list[float] | None = None,
) -> None:
    """Create a warm luxury Fmaj9 studio chord bed + subtle crystalline cut chimes."""
    import numpy as np

    n = max(1, int(round(duration_s * sample_rate)))
    t = np.linspace(0.0, duration_s, n, endpoint=False, dtype=np.float32)
    # Warm Fmaj9 harmonic chord pad (F2, C3, E3, G3, A3) with slow velvet LFO
    lfo = 0.70 + 0.30 * np.sin(2.0 * np.pi * 0.18 * t)
    pad = (
        0.42 * np.sin(2.0 * np.pi * 87.31 * t)
        + 0.24 * np.sin(2.0 * np.pi * 130.81 * t)
        + 0.14 * np.sin(2.0 * np.pi * 164.81 * t)
        + 0.12 * np.sin(2.0 * np.pi * 196.00 * t)
        + 0.08 * np.sin(2.0 * np.pi * 220.00 * t)
    ) * lfo

    # Subtle crystalline shimmer hit at each shot cut (0.25s exponential decay)
    if cut_times:
        for ct in cut_times:
            if ct <= 0.05 or ct >= duration_s - 0.15:
                continue
            s0 = int(ct * sample_rate)
            hit_len = min(n - s0, int(0.32 * sample_rate))
            if hit_len > 16:
                ht = np.linspace(0.0, hit_len / sample_rate, hit_len, endpoint=False, dtype=np.float32)
                env = np.exp(-12.0 * ht)
                chime = (0.6 * np.sin(2.0 * np.pi * 523.25 * ht) + 0.4 * np.sin(2.0 * np.pi * 783.99 * ht)) * env
                pad[s0 : s0 + hit_len] += 0.38 * chime

    fade = min(n // 4, int(0.4 * sample_rate))
    if fade > 0:
        pad[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
        pad[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
    pcm = np.clip(pad * 0.068 * 32767.0, -32767, 32767).astype(np.int16)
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


def _gtts_save(text: str, out_mp3: Path) -> None:
    from gtts import gTTS  # type: ignore

    tts = gTTS(text=text, lang="en", tld="com", slow=False)
    tts.save(str(out_mp3))


def _synthesize_reel_audio(
    shots: list[dict[str, Any]],
    *,
    ffmpeg: str,
    voice: str,
    work_dir: Path,
    default_seconds_per_shot: float = 4.2,
    enable_tts: bool = True,
) -> tuple[Path | None, list[tuple[float, float]], bool, str]:
    """Synthesize per-shot Edge-TTS (with retry + gTTS fallback) + normalized stereo mix."""
    import time

    windows: list[tuple[float, float]] = []
    shot_wavs: list[Path] = []
    used_tts = False
    tts_provider = "none"

    if enable_tts:
        voices_to_try = list(dict.fromkeys([voice, "en-US-GuyNeural", "en-US-JennyNeural"]))
        for engine_name in ("edge_tts", "gtts"):
            if engine_name == "edge_tts":
                for candidate_voice in voices_to_try:
                    for attempt in range(2):
                        try:
                            candidate_wavs: list[Path] = []
                            for idx, shot in enumerate(shots):
                                text = str(shot.get("narration") or shot.get("caption") or "").strip()
                                if not text:
                                    raise RuntimeError("empty_shot_narration")
                                mp3_path = work_dir / f"shot_{idx}.mp3"
                                raw_wav = work_dir / f"shot_{idx}_raw.wav"
                                padded_wav = work_dir / f"shot_{idx}.wav"
                                asyncio.run(_edge_tts_save(text, candidate_voice, mp3_path))
                                if not mp3_path.is_file() or mp3_path.stat().st_size == 0:
                                    raise RuntimeError("empty_tts_output")
                                subprocess.run(
                                    [ffmpeg, "-y", "-i", str(mp3_path), "-ar", "48000", "-ac", "2", str(raw_wav)],
                                    check=True,
                                    capture_output=True,
                                )
                                subprocess.run(
                                    [
                                        ffmpeg, "-y", "-i", str(raw_wav),
                                        "-af", "apad=pad_dur=0.30",
                                        "-ar", "48000", "-ac", "2", str(padded_wav),
                                    ],
                                    check=True,
                                    capture_output=True,
                                )
                                candidate_wavs.append(padded_wav)
                            shot_wavs = candidate_wavs
                            used_tts = True
                            tts_provider = f"edge_tts:{candidate_voice}"
                            break
                        except Exception:
                            shot_wavs = []
                            if attempt == 0:
                                time.sleep(0.5)
                    if used_tts:
                        break
            else:
                try:
                    candidate_wavs = []
                    for idx, shot in enumerate(shots):
                        text = str(shot.get("narration") or shot.get("caption") or "").strip()
                        if not text:
                            raise RuntimeError("empty_shot_narration")
                        mp3_path = work_dir / f"gtts_shot_{idx}.mp3"
                        raw_wav = work_dir / f"gtts_shot_{idx}_raw.wav"
                        padded_wav = work_dir / f"gtts_shot_{idx}.wav"
                        _gtts_save(text, mp3_path)
                        if not mp3_path.is_file() or mp3_path.stat().st_size == 0:
                            raise RuntimeError("empty_gtts_output")
                        subprocess.run(
                            [ffmpeg, "-y", "-i", str(mp3_path), "-ar", "48000", "-ac", "2", str(raw_wav)],
                            check=True,
                            capture_output=True,
                        )
                        subprocess.run(
                            [
                                ffmpeg, "-y", "-i", str(raw_wav),
                                "-af", "apad=pad_dur=0.30",
                                "-ar", "48000", "-ac", "2", str(padded_wav),
                            ],
                            check=True,
                            capture_output=True,
                        )
                        candidate_wavs.append(padded_wav)
                    shot_wavs = candidate_wavs
                    used_tts = True
                    tts_provider = "gtts:en"
                except Exception:
                    shot_wavs = []
                    used_tts = False
            if used_tts:
                break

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
        _generate_ambient_pad_wav(pad_wav, total_dur, cut_times=[w[0] for w in windows[1:]])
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
        return final_wav, windows, True, tts_provider

    # Offline / fallback timing + gentle ambient pad
    cursor = 0.0
    for _ in shots:
        windows.append((cursor, cursor + default_seconds_per_shot))
        cursor += default_seconds_per_shot
    pad_wav = work_dir / "fallback_pad.wav"
    _generate_ambient_pad_wav(pad_wav, max(cursor, 1.0), cut_times=[w[0] for w in windows[1:]])
    return pad_wav, windows, False, "none"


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


def _draw_karaoke_caption(
    draw: Any,
    text: str,
    *,
    x: int,
    y: int,
    max_width: int,
    font: Any,
    progress: float,
    accent: tuple[int, int, int],
    centered: bool = False,
) -> None:
    """Draw word-by-word kinetic karaoke highlight synced to shot progress."""
    words = [w for w in (text or "").strip().split() if w]
    if not words:
        return
    active_idx = min(len(words) - 1, int(max(0.0, min(0.999, progress)) * len(words)))

    # Wrap words into lines fitting max_width
    lines: list[list[tuple[int, str]]] = []
    cur_line: list[tuple[int, str]] = []
    cur_w = 0
    try:
        space_w = int(draw.textlength(" ", font=font))
    except Exception:
        space_w = 10
    for idx, w in enumerate(words):
        try:
            ww = int(draw.textlength(w, font=font))
        except Exception:
            ww = len(w) * 14
        if cur_line and cur_w + space_w + ww > max_width:
            lines.append(cur_line)
            cur_line = [(idx, w)]
            cur_w = ww
        else:
            cur_w = cur_w + (space_w if cur_line else 0) + ww
            cur_line.append((idx, w))
    if cur_line:
        lines.append(cur_line)

    line_h = max(24, int(getattr(font, "size", 28) * 1.38))
    for l_idx, line in enumerate(lines[:4]):
        line_str = " ".join(w for _, w in line)
        try:
            total_lw = int(draw.textlength(line_str, font=font))
        except Exception:
            total_lw = len(line_str) * 14
        cursor_x = x + (max_width - total_lw) // 2 if centered else x
        ly = y + l_idx * line_h
        for w_idx, w in line:
            if w_idx == active_idx:
                col = (accent[0], accent[1], accent[2], 255)
            elif w_idx < active_idx:
                col = (248, 250, 255, 245)
            else:
                col = (165, 172, 190, 200)
            draw.text((cursor_x + 1, ly + 1), w, fill=(0, 0, 0, 180), font=font)
            draw.text((cursor_x, ly), w, fill=col, font=font)
            try:
                ww = int(draw.textlength(w + " ", font=font))
            except Exception:
                ww = (len(w) + 1) * 14
            cursor_x += ww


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
    brand_tag: str = "VELOCE DESK",
    edition_index: int = 1,
    layout_mode: str | None = None,
    fonts: dict[str, Any] | None = None,
) -> bytes:
    """Render one 1080x1920 RGB24 Veloce Desk luxury editorial frame."""
    from PIL import Image, ImageDraw

    theme = THEMES.get(theme_name, THEMES["cyber_gold"])
    accent = theme["accent"]
    accent_soft = theme["accent_soft"]
    bg_top = theme["bg_top"]
    bg_bot = theme["bg_bot"]
    card_col = theme["card"]

    mode = layout_mode or IG_DIRECTOR_MODES[(edition_index + shot_index - 1) % len(IG_DIRECTOR_MODES)]
    ease_in = 1.0 - (1.0 - min(1.0, shot_progress / 0.22)) ** 3 if shot_progress < 0.22 else 1.0
    slide_y = int((1.0 - ease_in) * height * 0.025)

    if fonts is None:
        fonts = {
            "badge": _load_font(max(12, int(height * 0.016))),
            "headline": _load_font(max(20, int(height * 0.048))),
            "caption": _load_font(max(14, int(height * 0.025))),
            "meta": _load_font(max(11, int(height * 0.015))),
            "numeral": _load_font(max(44, int(height * 0.16))),
        }

    # 1. Background layer: GPU keyframe w/ Ken Burns OR Luxury Architectural Gradient + Studio Light
    if keyframe_img is not None:
        zoom = 1.0 + 0.09 * max(0.0, min(1.0, shot_progress))
        kw, kh = keyframe_img.size
        crop_w = int(kw / zoom)
        crop_h = int(kh / zoom)
        pan_x = int(((kw - crop_w) * 0.5) * (0.6 + 0.4 * math.sin(shot_index + shot_progress * 2.0)))
        pan_y = max(0, (kh - crop_h) // 2)
        cropped = keyframe_img.crop((pan_x, pan_y, pan_x + crop_w, pan_y + crop_h))
        img = cropped.resize((width, height), Image.Resampling.BICUBIC)
        draw = ImageDraw.Draw(img, "RGBA")
        draw.rectangle((0, 0, width, int(height * 0.25)), fill=(bg_top[0], bg_top[1], bg_top[2], 165))
        draw.rectangle((0, int(height * 0.48), width, height), fill=(bg_top[0], bg_top[1], bg_top[2], 215))
    else:
        img = Image.new("RGB", (width, height), bg_top)
        draw = ImageDraw.Draw(img, "RGBA")
        steps = min(height, 72)
        for step in range(steps):
            t = step / max(steps - 1, 1)
            col = tuple(int(bg_top[c] + (bg_bot[c] - bg_top[c]) * t) for c in range(3))
            y0 = int(step * height / steps)
            y1 = int((step + 1) * height / steps) + 1
            draw.rectangle((0, y0, width, y1), fill=col)

        if mode == "keynote_spotlight":
            # Sweeping studio softbox light cone + pulsing horizon grid
            sweep = math.sin(shot_progress * math.pi * 2.0 + edition_index) * width * 0.18
            cone = [
                (int(width * 0.5 + sweep * 0.4), 0),
                (int(width * 0.02 + sweep), int(height * 0.80)),
                (int(width * 0.98 + sweep), int(height * 0.80)),
            ]
            draw.polygon(cone, fill=(accent_soft[0], accent_soft[1], accent_soft[2], 42))
            gx, gy = int(width * 0.5 + sweep * 0.45), int(height * 0.37)
            for ring in range(6, 0, -1):
                r = int(min(width, height) * 0.11 * ring * (0.92 + 0.12 * energy))
                draw.ellipse((gx - r, gy - r, gx + r, gy + r), fill=(accent[0], accent[1], accent[2], max(8, 32 - ring * 4)))
        elif mode == "obsidian_prism":
            # Dynamic sweeping diagonal luxury prism shards + floating studio orb
            shift = int(math.sin(shot_progress * math.pi * 1.5) * width * 0.24 + shot_progress * width * 0.22)
            for b_i in range(4):
                bx = int(-width * 0.25 + b_i * width * 0.36 + shift)
                poly = [
                    (bx, 0),
                    (bx + int(width * 0.24), 0),
                    (bx + int(width * 0.64), height),
                    (bx + int(width * 0.40), height),
                ]
                draw.polygon(poly, fill=(accent[0], accent[1], accent[2], 24 + b_i * 7))
            orb_x = int(width * (0.25 + 0.50 * abs(math.sin(global_progress * math.pi * 3.0))))
            orb_y = int(height * (0.18 + 0.14 * math.cos(shot_progress * math.pi * 2.0)))
            for ring in range(4, 0, -1):
                rr = int(min(width, height) * 0.08 * ring)
                draw.ellipse((orb_x - rr, orb_y - rr, orb_x + rr, orb_y + rr), fill=(accent[0], accent[1], accent[2], 18))
        else:
            # editorial_split: sweeping asymmetric glow + colossal translucent step numeral
            gx = int(width * (0.35 + 0.45 * abs(math.sin(shot_progress * math.pi * 1.5))))
            gy = int(height * (0.28 + 0.12 * math.cos(shot_progress * math.pi * 2.0)))
            for ring in range(5, 0, -1):
                r = int(min(width, height) * 0.11 * ring * (0.92 + 0.10 * energy))
                draw.ellipse((gx - r, gy - r, gx + r, gy + r), fill=(accent_soft[0], accent_soft[1], accent_soft[2], max(8, 34 - ring * 4)))

        # Subtle drifting horizontal light scanline for continuous 24fps motion feel
        scan_y = int(height * (0.12 + 0.76 * ((shot_progress * 1.35 + shot_index * 0.2) % 1.0)))
        draw.rectangle((0, scan_y, width, scan_y + max(5, height // 240)), fill=(accent[0], accent[1], accent[2], 65))

    pad_x = max(20, int(width * 0.072))

    # 2. Sleek segmented chapter progress pips along top edge (instead of single bar)
    pip_y = max(16, int(height * 0.022))
    pip_h = max(5, height // 240)
    gap = max(6, width // 90)
    usable_w = width - 2 * pad_x - gap * max(0, shot_total - 1)
    pip_w = max(12, usable_w // max(1, shot_total))
    for p_i in range(shot_total):
        px = pad_x + p_i * (pip_w + gap)
        draw.rounded_rectangle((px, pip_y, px + pip_w, pip_y + pip_h), radius=pip_h // 2, fill=(255, 255, 255, 42))
        if p_i < shot_index:
            draw.rounded_rectangle((px, pip_y, px + pip_w, pip_y + pip_h), radius=pip_h // 2, fill=(accent[0], accent[1], accent[2], 240))
        elif p_i == shot_index:
            fill_pw = max(4, int(pip_w * max(0.05, min(1.0, shot_progress))))
            draw.rounded_rectangle((px, pip_y, px + fill_pw, pip_y + pip_h), radius=pip_h // 2, fill=(accent[0], accent[1], accent[2], 255))

    # 3. Minimalist Editorial Masthead (no boxy pill — crisp luxury wordmark + edition tag)
    mast_y = max(36, int(height * 0.052))
    draw.text((pad_x, mast_y), brand_tag.upper(), fill=(248, 250, 255, 235), font=fonts["badge"])
    ed_str = f"ED.{edition_index:02d}  •  {beat_label.upper()}"
    try:
        ed_w = int(draw.textlength(ed_str, font=fonts["meta"]))
    except Exception:
        ed_w = len(ed_str) * 10
    draw.text((width - pad_x - ed_w, mast_y + 2), ed_str, fill=(accent[0], accent[1], accent[2], 220), font=fonts["meta"])
    draw.line((pad_x, mast_y + max(24, int(height * 0.028)), width - pad_x, mast_y + max(24, int(height * 0.028))), fill=(accent[0], accent[1], accent[2], 95), width=max(1, width // 540))

    # 4. Layout-specific Hero Typography + Audio Visualizer (100% distinct from CH3)
    headline_str = (on_screen or caption or "").strip().upper()[:84]
    headline_lines = textwrap.wrap(headline_str, width=14 if mode == "editorial_split" else 15) or [headline_str]
    line_step = max(28, int(height * 0.056))
    shadow_off = max(2, width // 260)

    if mode == "editorial_split":
        # Colossal translucent chapter numeral on left + vertical gold hairline spine
        num_txt = f"{shot_index + 1:02d}"
        draw.text((pad_x - 6, int(height * 0.145) + slide_y // 2), num_txt, fill=(accent[0], accent[1], accent[2], 42), font=fonts["numeral"])
        spine_x = pad_x + max(12, int(width * 0.02))
        hl_start_y = int(height * 0.30) + slide_y
        hl_end_y = hl_start_y + len(headline_lines[:4]) * line_step + int(height * 0.015)
        draw.rectangle((spine_x, hl_start_y, spine_x + max(4, width // 180), hl_end_y), fill=(accent[0], accent[1], accent[2], 245))
        text_x = spine_x + max(18, int(width * 0.042))
        hl_y = hl_start_y
        for line in headline_lines[:4]:
            draw.text((text_x + shadow_off, hl_y + shadow_off), line, fill=(0, 0, 0, 210), font=fonts["headline"])
            draw.text((text_x, hl_y), line, fill=(252, 252, 255, 255), font=fonts["headline"])
            hl_y += line_step

        # Subtle horizontal voice energy ribbon
        rib_y = int(height * 0.61)
        rib_w = int((width - 2 * pad_x) * (0.25 + 0.75 * energy))
        draw.rounded_rectangle((pad_x, rib_y, width - pad_x, rib_y + max(6, height // 240)), radius=3, fill=(255, 255, 255, 30))
        draw.rounded_rectangle((pad_x, rib_y, pad_x + rib_w, rib_y + max(6, height // 240)), radius=3, fill=(accent[0], accent[1], accent[2], 235))

    elif mode == "obsidian_prism":
        # Orbital circular audio ring centered behind/above hero text
        ocx, ocy = width // 2, int(height * 0.28)
        base_r = max(42, int(min(width, height) * 0.095))
        spokes = 36
        for sp in range(spokes):
            ang = (2.0 * math.pi * sp / spokes) + shot_progress * 1.2
            pulse = 0.35 + 0.65 * abs(math.sin(shot_progress * 12.0 + sp * 0.5))
            sp_len = int(base_r * (0.18 + 0.55 * energy * pulse))
            x0 = ocx + int(math.cos(ang) * base_r)
            y0 = ocy + int(math.sin(ang) * base_r)
            x1 = ocx + int(math.cos(ang) * (base_r + sp_len))
            y1 = ocy + int(math.sin(ang) * (base_r + sp_len))
            draw.line((x0, y0, x1, y1), fill=(accent[0], accent[1], accent[2], 220), width=max(2, width // 260))
        draw.ellipse((ocx - base_r + 6, ocy - base_r + 6, ocx + base_r - 6, ocy + base_r - 6), fill=(card_col[0], card_col[1], card_col[2], 220), outline=(accent[0], accent[1], accent[2], 180), width=max(2, width // 360))
        num_s = f"{shot_index + 1:02d}"
        try:
            nw = int(draw.textlength(num_s, font=fonts["caption"]))
        except Exception:
            nw = 30
        draw.text((ocx - nw // 2, ocy - max(12, int(height * 0.015))), num_s, fill=(accent[0], accent[1], accent[2], 255), font=fonts["caption"])

        hl_y = int(height * 0.43) + slide_y
        for line in headline_lines[:4]:
            try:
                lw = int(draw.textlength(line, font=fonts["headline"]))
            except Exception:
                lw = len(line) * 28
            lx = max(pad_x, (width - lw) // 2)
            draw.text((lx + shadow_off, hl_y + shadow_off), line, fill=(0, 0, 0, 215), font=fonts["headline"])
            draw.text((lx, hl_y), line, fill=(252, 252, 255, 255), font=fonts["headline"])
            hl_y += line_step

    else:
        # keynote_spotlight: Floating frosted luxury glass plinth centered under softbox
        card_top = int(height * 0.25) + slide_y
        card_bot = int(height * 0.56) + slide_y
        draw.rounded_rectangle(
            (pad_x, card_top, width - pad_x, card_bot),
            radius=max(18, int(width * 0.036)),
            fill=(card_col[0], card_col[1], card_col[2], 175),
            outline=(accent[0], accent[1], accent[2], 145),
            width=max(2, width // 420),
        )
        hl_y = card_top + int(height * 0.055)
        for line in headline_lines[:4]:
            try:
                lw = int(draw.textlength(line, font=fonts["headline"]))
            except Exception:
                lw = len(line) * 28
            lx = max(pad_x + 12, (width - lw) // 2)
            draw.text((lx + shadow_off, hl_y + shadow_off), line, fill=(0, 0, 0, 220), font=fonts["headline"])
            draw.text((lx, hl_y), line, fill=(252, 252, 255, 255), font=fonts["headline"])
            hl_y += line_step

    # 5. Kinetic Word-by-Word Karaoke Subtitle Strip (clean editorial lower-third)
    sub_y = int(height * 0.675)
    draw.rounded_rectangle(
        (pad_x, sub_y - int(height * 0.02), width - pad_x, int(height * 0.875)),
        radius=max(14, int(width * 0.028)),
        fill=(8, 10, 18, 190),
        outline=(accent[0], accent[1], accent[2], 65),
        width=max(1, width // 540),
    )
    _draw_karaoke_caption(
        draw,
        (caption or "")[:180],
        x=pad_x + int(width * 0.045),
        y=sub_y + int(height * 0.012),
        max_width=width - 2 * pad_x - int(width * 0.09),
        font=fonts["caption"],
        progress=shot_progress,
        accent=accent,
        centered=(mode != "editorial_split"),
    )

    # 5b. Audio-synced vertical spectrum bars along footer (continuous 24fps motion cue)
    eq_y = int(height * 0.935)
    eq_max_h = max(16, int(height * 0.042))
    n_bars = 24
    eq_usable = width - 2 * pad_x
    bar_step = max(6, eq_usable // n_bars)
    bar_w = max(4, int(bar_step * 0.62))
    for b_idx in range(n_bars):
        bx = pad_x + b_idx * bar_step
        phase = abs(math.sin(shot_progress * 18.0 + b_idx * 0.65 + global_progress * 9.0))
        bh = max(6, int(eq_max_h * (0.22 + 0.78 * phase * (0.45 + 0.55 * energy))))
        draw.rounded_rectangle(
            (bx, eq_y - bh, bx + bar_w, eq_y),
            radius=max(2, bar_w // 3),
            fill=(accent[0], accent[1], accent[2], 210),
        )

    # 6. Cinematic directional light-sweep flash on shot entry (first 0.18 of shot)
    if shot_progress < 0.18:
        sweep_t = shot_progress / 0.18
        alpha = int(55 * (1.0 - sweep_t))
        sx = int(width * sweep_t)
        sw = max(40, int(width * 0.25))
        draw.rectangle((sx - sw, 0, sx + sw, height), fill=(accent[0], accent[1], accent[2], alpha))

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
    require_tts: bool | None = None,
    seconds_per_shot: float = 4.2,
) -> dict[str, Any]:
    """Render a multi-shot 9:16 Cinema Reel MP4 with neural voiceover + kinetic visuals."""
    ffmpeg = _ffmpeg_exe()
    if not ffmpeg:
        return {"ok": False, "reason": "ffmpeg_unavailable"}

    must_have_tts = enable_tts if require_tts is None else bool(require_tts)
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
    try:
        edition_index = max(1, int(draft.get("edition_index") or 1))
    except (TypeError, ValueError):
        edition_index = 1
    primary_layout = IG_DIRECTOR_MODES[(edition_index - 1) % len(IG_DIRECTOR_MODES)]
    voice = _resolve_tts_voice(root)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        work_dir = Path(tmp)
        audio_wav, windows, used_tts, tts_provider = _synthesize_reel_audio(
            shots,
            ffmpeg=ffmpeg,
            voice=voice,
            work_dir=work_dir,
            default_seconds_per_shot=seconds_per_shot,
            enable_tts=enable_tts,
        )
        if must_have_tts and not used_tts:
            return {"ok": False, "reason": "tts_required_but_unavailable", "used_tts": False}
        total_duration = max(windows[-1][1] if windows else 1.0, 1.0)
        energies = _compute_frame_energies(audio_wav, fps, total_duration) if audio_wav else []
        n_frames = max(1, int(round(total_duration * fps)))

        keyframes = [
            _load_keyframe_image(root, topic_id, idx, shot.get("shot_id", idx + 1))
            for idx, shot in enumerate(shots)
        ]
        fonts = {
            "badge": _load_font(max(12, int(height * 0.016))),
            "headline": _load_font(max(20, int(height * 0.048))),
            "caption": _load_font(max(14, int(height * 0.025))),
            "meta": _load_font(max(11, int(height * 0.015))),
            "numeral": _load_font(max(44, int(height * 0.16))),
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
                    edition_index=edition_index,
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
        "tts_provider": tts_provider,
        "tts_voice": voice if used_tts else None,
        "used_gpu_keyframes": any(k is not None for k in keyframes),
        "theme": theme_name,
        "edition_index": edition_index,
        "layout_mode": primary_layout,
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
    if enable_tts:
        media_qc_mod = _load_sibling("ch2_render_technical_qc.py")
        media_qc = media_qc_mod.evaluate_channel_media_qc(
            target, orientation="vertical", min_duration_sec=10.0, max_duration_sec=180.0
        )
        if not media_qc.get("ok"):
            return {"ok": False, "reason": "media_qc_failed", "media_qc": media_qc, "render": render}
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(
            f"::notice::IG cinema rendered slot={slot_id} topic={draft.get('topic_id')} "
            f"bytes={render.get('bytes')} dur={render.get('duration_seconds')}s "
            f"tts={render.get('used_tts')} theme={render.get('theme')} "
            f"edition={render.get('edition_index')} layout={render.get('layout_mode')}",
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
