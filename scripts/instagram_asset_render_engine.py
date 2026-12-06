#!/usr/bin/env python3
"""Instagram's real, end-to-end asset render engine: draft -> playable MP4.

Supports two modes while keeping all fail-closed QC contracts intact:
1. `produce_first_post(draft_path, ...)` — preserves the backward-compatible
   contract expected by `tests/test_instagram_asset_render_engine.py` and
   `scripts/instagram_readiness_gate.py`.
2. `render_cinema_reel(draft, out_path, ...)` / `--cinema` — renders a
   high-end 1080x1920 24fps vertical Reel with:
     - Per-shot neural voiceover or a locally synthesized, original soft-piano bed
     - Optional topic-specific keyframes with Ken Burns motion, plus warm
       golden-hour procedural styling for the nostalgia POV profile
     - Optional word-timed captions, restrained motion, and `-movflags +faststart`

Procedural music generation is not a third-party recording; this renderer does
not assess rights clearance or authorize publication.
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
DEFAULT_TTS_VOICE = "en-US-AvaMultilingualNeural"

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
    "nostalgia_golden_hour": {
        "bg_top": (250, 211, 164),
        "bg_bot": (105, 68, 82),
        "accent": (255, 231, 184),
        "accent_soft": (226, 153, 111),
        "card": (92, 59, 68),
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


def _ig_studio_mod():
    try:
        return _load_sibling("empire_studio_assets.py")
    except Exception:
        return None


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


DEFAULT_TEXT_CARD_STYLE: dict[str, Any] = {
    "enabled": True,
    "duration_seconds": 3.0,
    "beat_labels": {"hook": "HOOK", "reveal": "VALUE", "proof": "VALUE", "payoff": "SOLUTION", "solution": "SOLUTION", "cta": "CTA"},
    "theme_colors": "derived_from_visual_theme",
    "font_weight": "bold",
    "gradient": True,
    "glow": True,
    "safe_zone_percent": {"horizontal_margin": 7, "top": 16, "bottom": 46},
    "caption_safe_y_percent": 72,
    "bottom_ui_boundary_percent": 88,
}


def _load_text_card_style(root: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Load design-card rules from the existing IG playbook, fail closed on drift."""
    config_path = root / "config" / "ig-reel-playbook.json"
    if not config_path.is_file():
        return None, "render_style_config_missing"
    try:
        playbook = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None, "render_style_config_invalid"
    style = playbook.get("text_card_style") if isinstance(playbook, dict) else None
    if not isinstance(style, dict):
        return None, "render_style_config_missing_text_card_style"
    merged = {**DEFAULT_TEXT_CARD_STYLE, **style}
    safe = merged.get("safe_zone_percent")
    labels = merged.get("beat_labels")
    try:
        duration = float(merged.get("duration_seconds"))
        margin = float(safe.get("horizontal_margin")) if isinstance(safe, dict) else -1
        top = float(safe.get("top")) if isinstance(safe, dict) else -1
        bottom = float(safe.get("bottom")) if isinstance(safe, dict) else -1
        caption_y = float(merged.get("caption_safe_y_percent"))
        ui_bottom = float(merged.get("bottom_ui_boundary_percent"))
    except (TypeError, ValueError):
        return None, "render_style_config_invalid"
    if (
        merged.get("enabled") is not True
        or duration != 3.0
        or merged.get("theme_colors") != "derived_from_visual_theme"
        or merged.get("font_weight") != "bold"
        or merged.get("gradient") is not True
        or merged.get("glow") is not True
        or not isinstance(labels, dict)
        or not {"hook", "reveal", "proof", "payoff", "solution", "cta"}.issubset(labels)
        or any(not isinstance(value, str) or value not in {"HOOK", "VALUE", "SOLUTION", "CTA"} for value in labels.values())
        or not (3 <= margin <= 15 and 8 <= top < bottom <= 60)
        or not (55 <= caption_y < ui_bottom <= 95)
    ):
        return None, "render_style_config_invalid_or_unsafe"
    merged["duration_seconds"] = duration
    merged["safe_zone_percent"] = {"horizontal_margin": margin, "top": top, "bottom": bottom}
    merged["caption_safe_y_percent"] = caption_y
    merged["bottom_ui_boundary_percent"] = ui_bottom
    return merged, None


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
    music_style: str = "ambient_pad",
) -> None:
    """Create the existing ambient bed or an original, soft procedural piano motif."""
    import numpy as np

    n = max(1, int(round(duration_s * sample_rate)))
    t = np.linspace(0.0, duration_s, n, endpoint=False, dtype=np.float32)
    # Warm Fmaj9 harmonic chord pad (F2, C3, E3, G3, A3) with slow velvet LFO.
    lfo = 0.70 + 0.30 * np.sin(2.0 * np.pi * 0.18 * t)
    pad = (
        0.42 * np.sin(2.0 * np.pi * 87.31 * t)
        + 0.24 * np.sin(2.0 * np.pi * 130.81 * t)
        + 0.14 * np.sin(2.0 * np.pi * 164.81 * t)
        + 0.12 * np.sin(2.0 * np.pi * 196.00 * t)
        + 0.08 * np.sin(2.0 * np.pi * 220.00 * t)
    ) * lfo

    if music_style == "soft_piano_lofi":
        # Original 72-BPM arpeggio made from synthesized, low-velocity harmonics;
        # no recording or third-party music track is used.
        progression = (
            (174.61, 220.00, 261.63, 329.63),  # Fmaj7
            (146.83, 220.00, 261.63, 349.23),  # Dm7
            (116.54, 174.61, 220.00, 293.66),  # Bbmaj7
            (130.81, 196.00, 246.94, 329.63),  # C6
        )
        beat_s = 60.0 / 72.0
        piano = np.zeros(n, dtype=np.float32)
        note_count = int(math.ceil(duration_s / beat_s))
        for beat_index in range(note_count):
            start = int(beat_index * beat_s * sample_rate)
            if start >= n:
                break
            note_len = min(n - start, int(1.15 * beat_s * sample_rate))
            note_t = np.arange(note_len, dtype=np.float32) / sample_rate
            chord = progression[(beat_index // 4) % len(progression)]
            frequency = chord[beat_index % len(chord)]
            envelope = (1.0 - np.exp(-42.0 * note_t)) * np.exp(-3.4 * note_t)
            tone = (
                np.sin(2.0 * np.pi * frequency * note_t)
                + 0.28 * np.sin(2.0 * np.pi * frequency * 2.0 * note_t)
                + 0.10 * np.sin(2.0 * np.pi * frequency * 3.0 * note_t)
            )
            piano[start : start + note_len] += 0.42 * tone * envelope
        pad = 0.16 * pad + 0.84 * piano
    elif cut_times:
        # Subtle crystalline shimmer is reserved for the default ambient bed.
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
    music_gain = 0.15 if music_style == "soft_piano_lofi" else 0.068
    pcm = np.clip(pad * music_gain * 32767.0, -32767, 32767).astype(np.int16)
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
    music_style: str = "ambient_pad",
) -> tuple[Path | None, list[tuple[float, float]], bool, str]:
    """Synthesize per-shot Kokoro/Edge-TTS neural voiceover (never gTTS) + -14 LUFS master."""
    windows: list[tuple[float, float]] = []
    shot_wavs: list[Path] = []
    used_tts = False
    tts_provider = "none"
    studio = _ig_studio_mod()

    if enable_tts and studio is not None:
        try:
            candidate_wavs: list[Path] = []
            last_provider = "none"
            for idx, shot in enumerate(shots):
                text = str(shot.get("narration") or shot.get("caption") or "").strip()
                if not text:
                    raise RuntimeError("empty_shot_narration")
                raw_wav = work_dir / f"shot_{idx}_raw.wav"
                padded_wav = work_dir / f"shot_{idx}.wav"
                res = studio.synthesize_studio_speech(
                    text,
                    raw_wav,
                    channel="instagram",
                    edge_voices=tuple(dict.fromkeys([voice, "en-US-AvaMultilingualNeural", "en-IN-NeerjaNeural"])),
                    allow_gtts=False,
                )
                if not res.get("ok") or not raw_wav.is_file():
                    raise RuntimeError(str(res.get("reason") or "tts_failed"))
                last_provider = str(res.get("provider") or "studio_tts")
                subprocess.run(
                    [
                        ffmpeg, "-y", "-i", str(raw_wav),
                        "-af", "apad=pad_dur=0.28",
                        "-ar", "48000", "-ac", "2", str(padded_wav),
                    ],
                    check=True,
                    capture_output=True,
                )
                candidate_wavs.append(padded_wav)
            shot_wavs = candidate_wavs
            used_tts = True
            tts_provider = last_provider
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
        _generate_ambient_pad_wav(
            pad_wav,
            total_dur,
            cut_times=[w[0] for w in windows[1:]],
            music_style=music_style,
        )
        subprocess.run(
            [
                ffmpeg, "-y",
                "-i", str(voice_wav),
                "-i", str(pad_wav),
                "-filter_complex",
                "[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[v];[v][1:a]amix=inputs=2:duration=first:weights=1 0.25[m]",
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
    _generate_ambient_pad_wav(
        pad_wav,
        max(cursor, 1.0),
        cut_times=[w[0] for w in windows[1:]],
        music_style=music_style,
    )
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
    prev_keyframe_img: Any = None,
    blend_alpha: float = 1.0,
    caption_cues: list[dict[str, Any]] | None = None,
    current_time_s: float = 0.0,
    brand_tag: str = "VELOCE DESK",
    edition_index: int = 1,
    layout_mode: str | None = None,
    fonts: dict[str, Any] | None = None,
    one_line_title: bool = False,
    show_captions: bool = True,
    motion_style: str = "standard",
    card_label: str = "",
    text_card_style: dict[str, Any] | None = None,
) -> bytes:
    """Render one 1080x1920 RGB24 Veloce Desk luxury editorial frame."""
    from PIL import Image, ImageChops, ImageDraw

    theme = THEMES.get(theme_name, THEMES["cyber_gold"])
    accent = theme["accent"]
    accent_soft = theme["accent_soft"]
    bg_top = theme["bg_top"]
    bg_bot = theme["bg_bot"]
    studio = _ig_studio_mod()
    is_nostalgia = theme_name == "nostalgia_golden_hour"
    slow_dreamy = motion_style == "slow_dreamy"

    mode = layout_mode or IG_DIRECTOR_MODES[(edition_index + shot_index - 1) % len(IG_DIRECTOR_MODES)]
    ease_window = 0.38 if slow_dreamy else 0.20
    ease_in = 1.0 - (1.0 - min(1.0, shot_progress / ease_window)) ** 3 if shot_progress < ease_window else 1.0
    slide_y = int((1.0 - ease_in) * height * (0.008 if slow_dreamy else 0.022))

    if fonts is None:
        fonts = {
            "badge": _load_font(max(12, int(height * 0.015))),
            "headline": _load_font(max(20, int(height * 0.044))),
            "caption": _load_font(max(20, int(height * 0.044))),
            "meta": _load_font(max(11, int(height * 0.015))),
            "numeral": _load_font(max(44, int(height * 0.14))),
        }

    # 1. Background layer: Real AI / GPU Keyframe w/ Lanczos Ken Burns + cross-dissolve, OR Luxury Softbox Gradient
    if keyframe_img is not None and studio is not None:
        base_rgba = studio.render_ken_burns_frame(
            keyframe_img,
            width=width,
            height=height,
            progress=shot_progress,
            shot_index=shot_index,
            darken_top=0.16 if is_nostalgia else 0.45,
            darken_bottom=0.30 if is_nostalgia else 0.68,
        )
        if prev_keyframe_img is not None and blend_alpha < 1.0:
            prev_rgba = studio.render_ken_burns_frame(
                prev_keyframe_img,
                width=width,
                height=height,
                progress=1.0,
                shot_index=max(0, shot_index - 1),
                darken_top=0.16 if is_nostalgia else 0.45,
                darken_bottom=0.30 if is_nostalgia else 0.68,
            )
            base_rgba = Image.blend(prev_rgba, base_rgba, max(0.0, min(1.0, blend_alpha)))
        img = base_rgba
        draw = ImageDraw.Draw(img, "RGBA")
    elif keyframe_img is not None:
        zoom_amount = 0.035 if slow_dreamy else 0.09
        zoom = 1.0 + zoom_amount * max(0.0, min(1.0, shot_progress))
        kw, kh = keyframe_img.size
        crop_w = int(kw / zoom)
        crop_h = int(kh / zoom)
        pan_rate = 0.55 if slow_dreamy else 2.0
        pan_x = int(((kw - crop_w) * 0.5) * (0.6 + 0.4 * math.sin(shot_index + shot_progress * pan_rate)))
        pan_y = max(0, (kh - crop_h) // 2)
        cropped = keyframe_img.crop((pan_x, pan_y, pan_x + crop_w, pan_y + crop_h))
        img = cropped.resize((width, height), Image.Resampling.LANCZOS).convert("RGBA")
        draw = ImageDraw.Draw(img, "RGBA")
        top_alpha = 70 if is_nostalgia else 165
        bottom_alpha = 105 if is_nostalgia else 215
        draw.rectangle((0, 0, width, int(height * 0.25)), fill=(bg_top[0], bg_top[1], bg_top[2], top_alpha))
        draw.rectangle((0, int(height * 0.48), width, height), fill=(bg_top[0], bg_top[1], bg_top[2], bottom_alpha))
    else:
        img = Image.new("RGBA", (width, height), (*bg_top, 255))
        draw = ImageDraw.Draw(img, "RGBA")
        steps = min(height, 72)
        for step in range(steps):
            t = step / max(steps - 1, 1)
            col = tuple(int(bg_top[c] + (bg_bot[c] - bg_top[c]) * t) for c in range(3)) + (255,)
            y0 = int(step * height / steps)
            y1 = int((step + 1) * height / steps) + 1
            draw.rectangle((0, y0, width, y1), fill=col)

        if is_nostalgia:
            gx = int(width * (0.70 + 0.035 * math.sin(shot_progress * math.pi * 0.5)))
            gy = int(height * (0.22 + 0.018 * math.cos(shot_progress * math.pi * 0.5)))
            for ring in range(7, 0, -1):
                r = int(min(width, height) * 0.075 * ring)
                draw.ellipse(
                    (gx - r, gy - r, gx + r, gy + r),
                    fill=(accent_soft[0], accent_soft[1], accent_soft[2], max(5, 18 - ring)),
                )
            # A soft, low-contrast horizon glow replaces the cyber scan line.
            haze_y = int(height * (0.46 + 0.012 * math.sin(shot_progress * math.pi * 0.5)))
            draw.rectangle((0, haze_y, width, haze_y + max(8, height // 90)), fill=(255, 221, 177, 18))
        else:
            gx = int(width * (0.35 + 0.40 * abs(math.sin(shot_progress * math.pi * 1.5))))
            gy = int(height * (0.30 + 0.14 * math.cos(shot_progress * math.pi * 2.0)))
            for ring in range(6, 0, -1):
                r = int(min(width, height) * 0.11 * ring * (0.92 + 0.10 * energy))
                draw.ellipse((gx - r, gy - r, gx + r, gy + r), fill=(accent_soft[0], accent_soft[1], accent_soft[2], max(8, 34 - ring * 4)))
            scan_y = int(height * (0.12 + 0.76 * ((shot_progress * 1.35 + shot_index * 0.2) % 1.0)))
            draw.rectangle((0, scan_y, width, scan_y + max(5, height // 240)), fill=(accent[0], accent[1], accent[2], 65))

    pad_x = max(20, int(width * 0.072))

    # 2. Sleek segmented chapter progress pips along top edge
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

    # 3. Minimalist Editorial Masthead
    mast_y = max(34, int(height * 0.048))
    mast_ink = (86, 58, 60, 235) if is_nostalgia else (248, 250, 255, 235)
    draw.text((pad_x, mast_y), brand_tag.upper(), fill=mast_ink, font=fonts["badge"])

    # 4. Three-second design-grade HOOK/VALUE/SOLUTION/CTA glass card.
    card_box: tuple[int, int, int, int] | None = None
    if card_label and isinstance(text_card_style, dict):
        safe = text_card_style.get("safe_zone_percent") or {}
        margin_pct = float(safe.get("horizontal_margin", 7))
        top_pct = float(safe.get("top", 16))
        bottom_pct = float(safe.get("bottom", 46))
        x0 = int(width * margin_pct / 100.0)
        x1 = width - x0
        y0 = int(height * top_pct / 100.0)
        y1 = int(height * bottom_pct / 100.0)
        card_box = (x0, y0, x1, y1)
        radius = max(16, int(width * 0.035))
        if text_card_style.get("glow") is True:
            for glow in range(3, 0, -1):
                pad = glow * max(2, int(width * 0.004))
                alpha = 14 + (4 - glow) * 11
                draw.rounded_rectangle(
                    (x0 - pad, y0 - pad, x1 + pad, y1 + pad),
                    radius=radius + pad,
                    outline=(accent[0], accent[1], accent[2], alpha),
                    width=max(2, pad),
                )
        card_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        card_draw = ImageDraw.Draw(card_layer, "RGBA")
        if text_card_style.get("gradient") is True:
            bands = 36
            for band in range(bands):
                t = band / max(1, bands - 1)
                color = tuple(
                    int(theme["card"][c] * (1.0 - t) + accent_soft[c] * t)
                    for c in range(3)
                )
                alpha = int(232 - 26 * t)
                by0 = y0 + int((y1 - y0) * band / bands)
                by1 = y0 + int((y1 - y0) * (band + 1) / bands) + 1
                card_draw.rectangle((x0, by0, x1, by1), fill=(*color, alpha))
        else:
            card_draw.rounded_rectangle(card_box, radius=radius, fill=(*theme["card"], 236))
        card_mask = Image.new("L", (width, height), 0)
        ImageDraw.Draw(card_mask).rounded_rectangle(card_box, radius=radius, fill=255)
        card_layer.putalpha(ImageChops.multiply(card_layer.getchannel("A"), card_mask))
        img = Image.alpha_composite(img, card_layer)
        draw = ImageDraw.Draw(img, "RGBA")
        draw.rounded_rectangle(
            card_box,
            radius=radius,
            outline=(accent[0], accent[1], accent[2], 235),
            width=max(2, int(width * 0.004)),
        )
        label_font = fonts["badge"]
        label_x = x0 + max(18, int(width * 0.045))
        label_y = y0 + max(16, int(height * 0.025))
        draw.rounded_rectangle(
            (label_x - 10, label_y - 6, label_x + int(width * 0.22), label_y + int(height * 0.045)),
            radius=max(8, int(width * 0.02)),
            fill=(accent[0], accent[1], accent[2], 235),
        )
        draw.text((label_x, label_y), card_label.upper(), fill=(8, 10, 18, 255), font=label_font)

    # 5. Bold high-contrast card headline kept inside the configured UI-safe zone.
    raw_hl = (studio.clean_display_text(on_screen) if studio else (on_screen or "")).strip().upper()
    if raw_hl:
        headline_font = fonts["headline"]
        if one_line_title:
            raw_hl = " ".join(raw_hl.split())
            hl_lines = [raw_hl]
            max_line_width = max(1, width - 2 * pad_x - int(width * 0.06))
            font_size = int(getattr(headline_font, "size", max(20, int(height * 0.044))))
            min_font_size = max(8, int(min(width, height) * 0.024))
            while font_size > min_font_size:
                try:
                    text_width = float(draw.textlength(raw_hl, font=headline_font))
                except Exception:
                    text_width = len(raw_hl) * font_size * 0.58
                if text_width <= max_line_width:
                    break
                font_size = max(min_font_size, font_size - 2)
                headline_font = _load_font(font_size)
        else:
            hl_lines = textwrap.wrap(raw_hl, width=16) or [raw_hl]
        line_step = max(26, int(height * (0.040 if one_line_title else 0.049)))
        hl_y = (
            card_box[1] + int((card_box[3] - card_box[1]) * 0.34) + slide_y
            if card_box is not None
            else int(height * 0.105) + slide_y
        )
        stroke_w = max(2, int(height * 0.003))
        title_ink = (255, 247, 230, 255) if is_nostalgia else (252, 252, 255, 255)
        title_stroke = (76, 48, 56, 210) if is_nostalgia else (8, 10, 18, 255)
        if mode == "editorial_split":
            draw.rectangle(
                (pad_x, hl_y + 4, pad_x + max(5, width // 170), hl_y + len(hl_lines[:3]) * line_step - 4),
                fill=(*accent, 245),
            )
            tx = pad_x + max(14, int(width * 0.03))
            for line in hl_lines[:3]:
                draw.text((tx + 3, hl_y + 3), line, fill=(0, 0, 0, 220), font=headline_font)
                draw.text((tx, hl_y), line, fill=title_ink, font=headline_font, stroke_width=stroke_w, stroke_fill=title_stroke)
                hl_y += line_step
        else:
            for line in hl_lines[:3]:
                try:
                    lw = int(draw.textlength(line, font=headline_font))
                except Exception:
                    lw = len(line) * 26
                lx = max(pad_x, (width - lw) // 2)
                draw.text((lx + 3, hl_y + 3), line, fill=(0, 0, 0, 135 if is_nostalgia else 220), font=headline_font)
                draw.text((lx, hl_y), line, fill=title_ink, font=headline_font, stroke_width=stroke_w, stroke_fill=title_stroke)
                hl_y += line_step

    # 5. Viral 3–4 word speech-synced subtitles in IG Reels safe zone
    if show_captions and studio is not None and caption_cues:
        studio.draw_viral_captions(
            draw,
            caption_cues,
            current_time_s,
            width=width,
            y_center=int(height * float((text_card_style or {}).get("caption_safe_y_percent", 72)) / 100.0),
            font=fonts["caption"],
            highlight_rgb=accent,
            base_rgb=(255, 255, 255),
        )
    elif show_captions:
        _draw_karaoke_caption(
            draw,
            (caption or "")[:180],
            x=pad_x,
            y=int(height * (float((text_card_style or {}).get("caption_safe_y_percent", 72)) - 4) / 100.0),
            max_width=width - 2 * pad_x,
            font=fonts["caption"],
            progress=shot_progress,
            accent=accent,
            centered=(mode != "editorial_split"),
        )

    # 5b. Sleek audio-synced spectrum bars along lower safe edge
    ui_bottom = float((text_card_style or {}).get("bottom_ui_boundary_percent", 88))
    eq_y = int(height * min(0.86, (ui_bottom - 4) / 100.0))
    eq_max_h = max(10, int(height * (0.012 if slow_dreamy else 0.032)))
    n_bars = 14 if slow_dreamy else 24
    eq_usable = width - 2 * pad_x
    bar_step = max(6, eq_usable // n_bars)
    bar_w = max(4, int(bar_step * 0.60))
    for b_idx in range(n_bars):
        bx = pad_x + b_idx * bar_step
        motion_rate = 3.5 if slow_dreamy else 18.0
        global_rate = 2.0 if slow_dreamy else 9.0
        phase = abs(math.sin(shot_progress * motion_rate + b_idx * 0.65 + global_progress * global_rate))
        bh = max(4, int(eq_max_h * (0.20 + 0.55 * phase * (0.45 + 0.55 * energy))))
        draw.rounded_rectangle(
            (bx, eq_y - bh, bx + bar_w, eq_y),
            radius=max(2, bar_w // 3),
            fill=(accent[0], accent[1], accent[2], 210),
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
    require_tts: bool | None = None,
    seconds_per_shot: float = 4.2,
) -> dict[str, Any]:
    """Render a multi-shot 9:16 Cinema Reel MP4 with neural voiceover + real AI visuals."""
    import hashlib

    ffmpeg = _ffmpeg_exe()
    if not ffmpeg:
        return {"ok": False, "reason": "ffmpeg_unavailable"}

    try:
        quality_gate = _load_sibling("instagram_quality_gate.py")
        visual_text_gate = quality_gate.evaluate_visible_text(draft)
    except Exception:
        visual_text_gate = {"ok": False, "failures": ["visual_text_gate_unavailable"]}
    if not isinstance(visual_text_gate, dict) or visual_text_gate.get("ok") is not True:
        return {
            "ok": False,
            "reason": "visual_text_gate_failed",
            "visual_text_gate": visual_text_gate,
            "authorizes_publish": False,
        }
    text_card_style, style_error = _load_text_card_style(root)
    if style_error or not isinstance(text_card_style, dict):
        return {"ok": False, "reason": style_error or "render_style_config_invalid", "authorizes_publish": False}

    voiceover_mode = str(draft.get("voiceover_mode") or "narration").strip().lower()
    if voiceover_mode not in {"narration", "music_only"}:
        voiceover_mode = "narration"
    use_tts = enable_tts and voiceover_mode != "music_only"
    must_have_tts = use_tts if require_tts is None else bool(require_tts)
    render_pacing = str(draft.get("render_pacing") or "standard").strip().lower()
    if render_pacing not in {"standard", "slow_dreamy"}:
        render_pacing = "standard"
    show_captions = draft.get("show_captions") is not False
    title_card_only = draft.get("title_card_only") is True
    title_card = str(draft.get("title_card") or draft.get("title") or "").strip()
    requested_music_style = str(draft.get("music_style") or "ambient_pad").strip().lower()
    music_style = requested_music_style if requested_music_style in {"ambient_pad", "soft_piano_lofi"} else "ambient_pad"
    try:
        effective_seconds_per_shot = float(draft.get("seconds_per_shot", seconds_per_shot))
    except (TypeError, ValueError):
        return {"ok": False, "reason": "invalid_seconds_per_shot"}
    if not math.isfinite(effective_seconds_per_shot) or not 1.0 <= effective_seconds_per_shot <= 12.0:
        return {"ok": False, "reason": "invalid_seconds_per_shot"}

    shots = draft.get("shots")
    if not isinstance(shots, list) or not shots:
        caption = str(draft.get("caption") or "A visual story from Veloce Desk.").strip()
        shots = [
            {
                "shot_id": 1,
                "beat": "story",
                "on_screen": str(draft.get("title") or "VELOCE DESK"),
                "caption": "",
                "narration": caption,
            }
        ]
        show_captions = False

    topic_id = str(draft.get("topic_id") or "ig-topic").strip() or "ig-topic"
    theme_name = str(draft.get("visual_theme") or "cyber_gold")
    try:
        edition_index = max(1, int(draft.get("edition_index") or 1))
    except (TypeError, ValueError):
        edition_index = 1
    primary_layout = "keynote_spotlight" if render_pacing == "slow_dreamy" else IG_DIRECTOR_MODES[(edition_index - 1) % len(IG_DIRECTOR_MODES)]
    voice = _resolve_tts_voice(root)
    studio = _ig_studio_mod()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        work_dir = Path(tmp)
        audio_wav, windows, used_tts, tts_provider = _synthesize_reel_audio(
            shots,
            ffmpeg=ffmpeg,
            voice=voice,
            work_dir=work_dir,
            default_seconds_per_shot=effective_seconds_per_shot,
            enable_tts=use_tts,
            music_style=music_style,
        )
        if must_have_tts and not used_tts:
            return {"ok": False, "reason": "tts_required_but_unavailable", "used_tts": False}
        from PIL import Image

        total_duration = max(windows[-1][1] if windows else 1.0, 1.0)
        energies = _compute_frame_energies(audio_wav, fps, total_duration) if audio_wav else []
        n_frames = max(1, int(round(total_duration * fps)))

        # Load cached GPU keyframe OR fetch bespoke high-res AI images concurrently
        allow_remote = min(width, height) >= 500 and studio is not None
        kf_dir = root / "instagram" / "production" / "keyframes" / topic_id
        keyframes: list[Any] = [None] * len(shots)
        visual_sources: list[str] = ["procedural_studio"] * len(shots)
        pending_specs: list[dict[str, Any]] = []
        pending_indices: list[int] = []
        for idx, shot in enumerate(shots):
            s_dict = shot if isinstance(shot, dict) else {}
            sid = s_dict.get("shot_id", idx + 1)
            kf = _load_keyframe_image(root, topic_id, idx, sid)
            if kf is not None:
                keyframes[idx] = kf
                visual_sources[idx] = "gpu_keyframe"
                continue
            if allow_remote:
                prompt_base = str(
                    s_dict.get("image_prompt")
                    or s_dict.get("caption")
                    or s_dict.get("on_screen")
                    or "luxury futuristic tech studio"
                ).strip()
                visual_policy = quality_gate._visual_policy()
                negative_prompt = str(visual_policy.get("visual_prompt_negative") or "no text, no logos, no watermark, no desi motifs or elements")
                prompt = f"{prompt_base}. {negative_prompt}"
                seed_val = int(hashlib.sha256(f"{topic_id}:{sid}".encode("utf-8")).hexdigest()[:8], 16)
                pending_specs.append({"prompt": prompt, "out_path": kf_dir / f"shot_{sid}.png", "seed": seed_val})
                pending_indices.append(idx)

        if pending_specs and studio is not None:
            batch_fn = getattr(studio, "fetch_cinematic_visuals_batch", None)
            batch_res = (
                batch_fn(pending_specs, width=width, height=height, max_workers=4)
                if callable(batch_fn)
                else [studio.fetch_cinematic_visual(**sp, width=width, height=height) for sp in pending_specs]
            )
            for idx, sp, vres in zip(pending_indices, pending_specs, batch_res):
                kf_path = Path(sp["out_path"])
                if vres.get("ok") and kf_path.is_file():
                    try:
                        keyframes[idx] = Image.open(kf_path).convert("RGB")
                        visual_sources[idx] = str(vres.get("source") or "remote_ai")
                    except Exception:
                        pass

        shot_cues: list[list[dict[str, Any]]] = []
        if show_captions and studio is not None:
            for idx, (t0, t1) in enumerate(windows):
                s_dict = shots[idx] if idx < len(shots) and isinstance(shots[idx], dict) else {}
                cap_txt = str(s_dict.get("narration") or s_dict.get("caption") or "").strip()
                shot_cues.append(studio.build_word_timed_captions(cap_txt, t0, t1, words_per_cue=4))

        fonts = {
            "badge": _load_font(max(12, int(height * 0.015))),
            "headline": _load_font(max(20, int(height * 0.044))),
            "caption": _load_font(max(20, int(height * 0.044))),
            "meta": _load_font(max(11, int(height * 0.015))),
            "numeral": _load_font(max(44, int(height * 0.14))),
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

        fade_s = 0.80 if render_pacing == "slow_dreamy" else 0.30
        err_log = work_dir / "ffmpeg_err.log"
        frames_written = 0
        with err_log.open("wb") as err_f:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err_f)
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
                    blend_alpha = min(1.0, (t - t0) / fade_s) if (s_idx > 0 and (t - t0) < fade_s) else 1.0
                    beat = str(shot.get("beat") or "").strip().lower()
                    card_label = (text_card_style.get("beat_labels") or {}).get(beat, "")
                    card_active = bool(card_label) and (t - t0) < float(text_card_style["duration_seconds"])
                    visible_on_screen = (
                        title_card if title_card_only and s_idx == 0
                        else "" if title_card_only
                        else str(shot.get("on_screen") or shot.get("caption") or "")
                    )
                    if not title_card_only and beat in (text_card_style.get("beat_labels") or {}) and not card_active:
                        visible_on_screen = ""
                    frame = _render_cinema_frame(
                        width=width,
                        height=height,
                        theme_name=theme_name,
                        shot_index=s_idx,
                        shot_total=len(shots),
                        shot_progress=s_prog,
                        global_progress=g_prog,
                        on_screen=visible_on_screen,
                        caption=str(shot.get("caption") or ""),
                        beat_label=str(shot.get("beat") or "beat"),
                        energy=energies[i] if i < len(energies) else 0.3,
                        keyframe_img=keyframes[s_idx] if s_idx < len(keyframes) else None,
                        prev_keyframe_img=keyframes[s_idx - 1] if s_idx > 0 else None,
                        blend_alpha=blend_alpha,
                        caption_cues=shot_cues[s_idx] if s_idx < len(shot_cues) else None,
                        current_time_s=t,
                        edition_index=edition_index,
                        layout_mode=primary_layout if render_pacing == "slow_dreamy" else None,
                        fonts=fonts,
                        one_line_title=title_card_only and s_idx == 0,
                        show_captions=show_captions,
                        motion_style=render_pacing,
                        card_label=card_label if card_active and not title_card_only else "",
                        text_card_style=text_card_style,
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
                proc.wait(timeout=180)
            except subprocess.TimeoutExpired:
                proc.kill()
                return {"ok": False, "reason": "ffmpeg_timeout"}
        err = err_log.read_bytes() if err_log.is_file() else b""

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
        "tts_voice": tts_provider if used_tts else None,
        "used_gpu_keyframes": any(k is not None for k in keyframes),
        "visual_sources": visual_sources,
        "theme": theme_name,
        "music_style": music_style,
        "voiceover_mode": voiceover_mode,
        "render_pacing": render_pacing,
        "title_card_only": title_card_only,
        "edition_index": edition_index,
        "layout_mode": primary_layout,
        "design_cards_enabled": text_card_style.get("enabled") is True,
        "design_card_duration_seconds": text_card_style.get("duration_seconds"),
        "design_card_labels": text_card_style.get("beat_labels"),
        "design_card_safe_zone_percent": text_card_style.get("safe_zone_percent"),
        "design_card_color_source": text_card_style.get("theme_colors"),
        "visual_text_gate": visual_text_gate,
        "authorizes_publish": False,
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
    shots = draft.get("shots") if isinstance(draft.get("shots"), list) else []
    first_shot = next((row for row in shots if isinstance(row, dict)), {})
    if draft.get("title_card_only") is True:
        visible_copy = str(draft.get("title_card") or draft.get("title") or "VELOCE DESK")
    else:
        visible_copy = str(first_shot.get("on_screen") or first_shot.get("caption") or "A CREATOR STORY")
    shot_draft = {
        "slot_id": slot_id,
        "shots": [{
            "shot_id": first_shot.get("shot_id", 1),
            "beat": str(first_shot.get("beat") or "post"),
            "on_screen": visible_copy,
            "caption": visible_copy,
        }],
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
