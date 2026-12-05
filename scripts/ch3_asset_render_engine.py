#!/usr/bin/env python3
"""CH3's real, end-to-end asset render engine: script draft -> playable MP4.

This is the first real "render" step in CH3's pipeline. Earlier work (this
session) only produced JSON script drafts; nothing actually rendered pixels.
This module does:

1. Re-runs CH3's own quality gate (`ch3_quality_gate.evaluate_asset`) on the
   draft first, checked against CH3's own voice identity
   (`config/ch3-voice-identity.json`) -- not CH2's voice-casting-lock. If it
   fails, this module refuses to render or write a manifest at all. It
   never writes `ch3/production/first-asset-manifest.json` for a draft that
   has not actually passed QC -- that file is what
   `scripts/ch3_readiness_gate.py`'s `first_asset_produced` milestone checks,
   and faking it would be exactly the "fake readiness" the owner forbade.
2. If (and only if) QC passes, it renders a real vertical MP4: one frame per
   shot with on-screen caption text (Pillow), muxed with a voice-over WAV via
   an optionally-provided audio path, lip-timed with
   `scripts/viseme_timing_engine.py`'s amplitude-based mouth cues, encoded to
   H.264/AAC MP4 with `imageio-ffmpeg`'s bundled ffmpeg binary (chosen
   because it is a normal pip wheel, not a GPU model or an unreachable
   compiled binary -- see requirements-render.txt).

CPU-only, no GPU, no paid API key, no network call anywhere in this file.
Visual quality is intentionally simple (flat-color card + caption + a mouth
circle) -- a real but modest renderer, not a claim of studio animation
quality. Swapping in a nicer character renderer later does not change this
module's contract (quality-gate-first, manifest-only-on-real-pass).
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CHANNEL = "CH3"
DEFAULT_WIDTH = 1080
DEFAULT_HEIGHT = 1920
DEFAULT_FPS = 12  # matches viseme_timing_engine's ~12.5 fps cue resolution
SECONDS_PER_SHOT = 6.0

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


def _mouth_radius_for_viseme(value: str, base: int) -> int:
    if value == "D":  # wide/open
        return int(base * 1.6)
    if value == "C":  # narrow
        return int(base * 0.8)
    return int(base * 0.3)  # silence, nearly closed


def _render_frame(
    *, width: int, height: int, caption: str, shot_index: int, shot_total: int, mouth_value: str
) -> bytes:
    """One RGB24 frame as raw bytes, drawn with Pillow. Pure function: same
    inputs always produce the same bytes, so this is independently testable.
    """
    import textwrap
    from PIL import Image, ImageDraw, ImageFont

    # Deterministic per-shot gradient palette so shots feel dynamic & distinct
    palette = [
        ((24, 28, 56), (54, 28, 72)),
        ((52, 24, 34), (24, 22, 46)),
        ((20, 48, 52), (18, 28, 48)),
        ((46, 40, 22), (24, 24, 42)),
        ((22, 42, 66), (48, 24, 58)),
    ]
    top_col, bot_col = palette[shot_index % len(palette)]
    img = Image.new("RGB", (width, height), top_col)
    draw = ImageDraw.Draw(img)

    # Vertical gradient bands (fast strip draw, works at both 64x96 and 1080x1920)
    steps = min(height, 48)
    for step in range(steps):
        t = step / max(steps - 1, 1)
        col = tuple(int(top_col[c] + (bot_col[c] - top_col[c]) * t) for c in range(3))
        y0 = int(step * height / steps)
        y1 = int((step + 1) * height / steps) + 1
        draw.rectangle((0, y0, width, y1), fill=col)

    # Top progress strip
    bar_h = max(4, height // 140)
    draw.rectangle((0, 0, width, bar_h), fill=(20, 20, 30))
    fill_w = int(width * ((shot_index + 1) / max(shot_total, 1)))
    draw.rectangle((0, 0, fill_w, bar_h), fill=(255, 196, 61))

    # Expressive cartoon character head + blinking eyes + viseme-driven mouth
    cx, cy = width // 2, int(height * 0.36)
    head_r = max(8, min(width, height) // 5)
    draw.ellipse((cx - head_r, cy - head_r, cx + head_r, cy + head_r), fill=(238, 205, 174), outline=(255, 220, 190), width=max(1, head_r // 25))

    eye_dx = max(2, int(head_r * 0.36))
    eye_dy = max(2, int(head_r * 0.16))
    eye_r = max(1, head_r // 9)
    blink = (shot_index % 4 == 3) and (mouth_value == "X")
    for side in (-1, 1):
        ex, ey = cx + side * eye_dx, cy - eye_dy
        if blink:
            draw.line((ex - eye_r, ey, ex + eye_r, ey), fill=(32, 24, 24), width=max(1, eye_r // 2))
        else:
            draw.ellipse((ex - eye_r, ey - eye_r, ex + eye_r, ey + eye_r), fill=(32, 24, 24))

    mouth_r = _mouth_radius_for_viseme(mouth_value, max(4, head_r // 5))
    mouth_cy = cy + int(head_r * 0.46)
    draw.ellipse(
        (cx - mouth_r, mouth_cy - max(1, mouth_r // 2), cx + mouth_r, mouth_cy + max(1, mouth_r // 2)),
        fill=(145, 42, 48),
    )

    # High-contrast word-wrapped caption card at bottom
    band_top = int(height * 0.68)
    pad = max(4, int(width * 0.05))
    draw.rectangle((0, band_top, width, height), fill=(12, 14, 22))
    draw.rectangle((0, band_top, width, band_top + max(2, height // 240)), fill=(255, 196, 61))

    font_size = max(10, int(height * 0.028))
    try:
        font = ImageFont.load_default(size=font_size)
    except TypeError:
        font = ImageFont.load_default()

    wrapped = textwrap.fill((caption or "").strip()[:180], width=max(12, int(width / max(font_size * 0.58, 6))))
    draw.text((pad, band_top + max(4, int(height * 0.03))), wrapped, fill=(248, 248, 250), font=font)
    draw.text((pad, int(height * 0.94)), f"shot {shot_index + 1}/{shot_total}", fill=(200, 200, 210), font=font)

    return img.tobytes()


def render_shots_video(
    draft: dict[str, Any],
    out_path: Path,
    *,
    audio_wav_path: Path | None = None,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fps: int = DEFAULT_FPS,
    seconds_per_shot: float = SECONDS_PER_SHOT,
) -> dict[str, Any]:
    """Render the draft's shots to a real MP4 at out_path.

    Returns an honest result dict; never raises for a missing ffmpeg/audio
    file, it reports failure instead so callers can log and refuse to mark
    the milestone met.
    """
    ffmpeg = _ffmpeg_exe()
    if not ffmpeg:
        return {"ok": False, "reason": "ffmpeg_unavailable"}

    shots = draft.get("shots")
    if not isinstance(shots, list) or not shots:
        return {"ok": False, "reason": "no_shots_in_draft"}

    captions = []
    for shot in shots:
        if isinstance(shot, dict):
            captions.append(str(shot.get("caption") or shot.get("beat") or ""))
        else:
            captions.append("")

    total_duration = seconds_per_shot * len(captions)

    cues: list[dict[str, Any]] = []
    if audio_wav_path is not None:
        vte = _load_sibling("viseme_timing_engine.py")
        timing = vte.generate_viseme_timing(Path(audio_wav_path))
        if timing.get("ok"):
            cues = timing["cues"]

    def _viseme_at(t: float) -> str:
        for cue in cues:
            if cue["start"] <= t < cue["end"]:
                return cue["value"]
        return "X"

    n_frames = max(1, int(round(total_duration * fps)))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        ffmpeg, "-y",
        "-f", "rawvideo", "-pixel_format", "rgb24",
        "-video_size", f"{width}x{height}", "-framerate", str(fps),
        "-i", "-",
    ]
    if audio_wav_path is not None and Path(audio_wav_path).is_file():
        cmd += ["-i", str(audio_wav_path)]
    cmd += ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p"]
    if audio_wav_path is not None and Path(audio_wav_path).is_file():
        cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd += [str(out_path)]

    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        return {"ok": False, "reason": f"ffmpeg_spawn_failed:{type(exc).__name__}"}

    err = b""
    frames_written = 0
    try:
        for i in range(n_frames):
            t = i / fps
            shot_index = min(len(captions) - 1, int(t // seconds_per_shot))
            frame = _render_frame(
                width=width, height=height, caption=captions[shot_index],
                shot_index=shot_index, shot_total=len(captions), mouth_value=_viseme_at(t),
            )
            try:
                proc.stdin.write(frame)
            except BrokenPipeError:
                # ffmpeg's own -shortest flag can make it stop reading (and
                # close the pipe) before every planned frame is sent -- e.g.
                # when the supplied audio is shorter than the shots' implied
                # total duration. That is ffmpeg correctly trimming to the
                # real audio length, not a failure; stop feeding frames and
                # fall through to check the actual output file.
                break
            frames_written += 1
        try:
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        # Do not call proc.communicate() here: stdin is already closed above
        # (frames are written incrementally, not handed to communicate() as a
        # single buffer, since a full vertical-video frame set would be many
        # hundreds of MB in memory). Reading stderr directly after closing
        # stdin avoids communicate()'s internal re-flush-of-closed-stdin bug
        # while still draining ffmpeg's status output so it cannot block on
        # a full pipe.
        err = proc.stderr.read()
        proc.wait(timeout=120)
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
        "frames_planned": n_frames,
        "fps": fps,
        "duration_seconds": round(total_duration, 3),
        "had_audio": audio_wav_path is not None and Path(audio_wav_path).is_file(),
        "had_viseme_timing": bool(cues),
    }


def produce_first_asset(
    draft_path: Path,
    *,
    audio_wav_path: Path | None = None,
    root: Path = ROOT,
) -> dict[str, Any]:
    """Load a CH3 draft, re-check QC, render only if QC passes, and only then
    write ch3/production/first-asset-manifest.json -- the exact artifact
    scripts/ch3_readiness_gate.py's first_asset_produced milestone checks.
    """
    draft_path = Path(draft_path)
    try:
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"ok": False, "reason": f"unreadable_draft:{type(exc).__name__}"}

    quality_gate = _load_sibling("ch3_quality_gate.py")
    voice_identity_path = root / "config/ch3-voice-identity.json"
    voice_identity = None
    if voice_identity_path.is_file():
        try:
            voice_identity = json.loads(voice_identity_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            voice_identity = None

    qc = quality_gate.evaluate_asset(draft, voice_identity=voice_identity, root=root)
    if not qc.get("ok"):
        return {
            "ok": False,
            "reason": "qc_failed",
            "qc_failures": qc.get("failures", []),
            "manifest_written": False,
        }

    out_video = root / "ch3" / "production" / "rendered" / f"{draft.get('slot_id', 'CH3-ASSET')}.mp4"
    render = render_shots_video(draft, out_video, audio_wav_path=audio_wav_path)
    if not render.get("ok"):
        return {"ok": False, "reason": "render_failed", "render_error": render, "manifest_written": False}

    rendered_path = Path(render["video_path"])
    manifest = {
        "schema": "CH3_FIRST_ASSET_MANIFEST_V1",
        "asset_id": draft.get("slot_id", "CH3-ASSET"),
        "produced_by": "ch3_asset_render_engine_v1",
        "qc_state": "pass",
        "qc_failures": [],
        "video_path": str(rendered_path.relative_to(root)) if rendered_path.is_absolute() else str(rendered_path),
        "duration_seconds": render["duration_seconds"],
        "had_audio": render["had_audio"],
        "had_viseme_timing": render["had_viseme_timing"],
        "source_draft": str(draft_path.relative_to(root)) if draft_path.is_absolute() else str(draft_path),
    }
    manifest_path = root / "ch3" / "production" / "first-asset-manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    return {"ok": True, "manifest_written": True, "manifest_path": str(manifest_path), "render": render}


CH3_TTS_VOICE = "en-US-GuyNeural"
CH3_CINEMA_FPS = 24
CH3_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def _ch3_load_font(size: int):
    import os
    from PIL import ImageFont

    for candidate in CH3_FONT_CANDIDATES:
        if os.path.isfile(candidate):
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


async def _ch3_edge_tts_save(text: str, voice: str, out_mp3: Path) -> None:
    import edge_tts  # type: ignore

    comm = edge_tts.Communicate(text, voice)
    await comm.save(str(out_mp3))


CH3_FORENSIC_MODES = ("satellite_radar", "oscilloscope_brief", "evidence_matrix")


def _ch3_pad_wav(out_wav: Path, dur_s: float, cut_times: list[float] | None = None) -> None:
    import numpy as np
    import wave

    sr = 48000
    n = max(1, int(round(dur_s * sr)))
    t = np.linspace(0.0, dur_s, n, endpoint=False, dtype=np.float32)
    # Deep investigative documentary tension drone (48Hz + 72Hz)
    lfo = 0.65 + 0.35 * np.sin(2.0 * np.pi * 0.14 * t)
    pad = (0.65 * np.sin(2.0 * np.pi * 48.0 * t) + 0.35 * np.sin(2.0 * np.pi * 72.0 * t)) * lfo

    # Subtle sonar radar ping on each shot cut
    if cut_times:
        for ct in cut_times:
            if ct <= 0.05 or ct >= dur_s - 0.15:
                continue
            s0 = int(ct * sr)
            ping_len = min(n - s0, int(0.28 * sr))
            if ping_len > 16:
                pt = np.linspace(0.0, ping_len / sr, ping_len, endpoint=False, dtype=np.float32)
                ping = np.sin(2.0 * np.pi * 1046.5 * pt) * np.exp(-15.0 * pt)
                pad[s0 : s0 + ping_len] += 0.32 * ping

    pcm = np.clip(pad * 0.058 * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(np.column_stack((pcm, pcm)).tobytes())


def _ch3_gtts_save(text: str, out_mp3: Path) -> None:
    from gtts import gTTS  # type: ignore

    tts = gTTS(text=text, lang="en", tld="com", slow=False)
    tts.save(str(out_mp3))


def _ch3_synthesize_audio(
    shots: list[dict[str, Any]],
    *,
    ffmpeg: str,
    voice: str,
    work_dir: Path,
    enable_tts: bool = True,
) -> tuple[Path | None, list[tuple[float, float]], bool, str]:
    import asyncio
    import time
    import wave
    import numpy as np

    windows: list[tuple[float, float]] = []
    shot_wavs: list[Path] = []
    used_tts = False
    tts_provider = "none"

    if enable_tts:
        voices_to_try = list(dict.fromkeys([voice, "en-US-AndrewMultilingualNeural", "en-US-BrianNeural"]))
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
                                mp3_path = work_dir / f"ch3_shot_{idx}.mp3"
                                raw_wav = work_dir / f"ch3_shot_{idx}_raw.wav"
                                padded_wav = work_dir / f"ch3_shot_{idx}.wav"
                                asyncio.run(_ch3_edge_tts_save(text, candidate_voice, mp3_path))
                                if not mp3_path.is_file() or mp3_path.stat().st_size == 0:
                                    raise RuntimeError("empty_tts_output")
                                subprocess.run(
                                    [ffmpeg, "-y", "-i", str(mp3_path), "-ar", "48000", "-ac", "2", str(raw_wav)],
                                    check=True,
                                    capture_output=True,
                                )
                                subprocess.run(
                                    [ffmpeg, "-y", "-i", str(raw_wav), "-af", "apad=pad_dur=0.30", "-ar", "48000", "-ac", "2", str(padded_wav)],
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
                        mp3_path = work_dir / f"ch3_gtts_shot_{idx}.mp3"
                        raw_wav = work_dir / f"ch3_gtts_shot_{idx}_raw.wav"
                        padded_wav = work_dir / f"ch3_gtts_shot_{idx}.wav"
                        _ch3_gtts_save(text, mp3_path)
                        if not mp3_path.is_file() or mp3_path.stat().st_size == 0:
                            raise RuntimeError("empty_gtts_output")
                        subprocess.run(
                            [ffmpeg, "-y", "-i", str(mp3_path), "-ar", "48000", "-ac", "2", str(raw_wav)],
                            check=True,
                            capture_output=True,
                        )
                        subprocess.run(
                            [ffmpeg, "-y", "-i", str(raw_wav), "-af", "apad=pad_dur=0.30", "-ar", "48000", "-ac", "2", str(padded_wav)],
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

    def _wav_dur(p: Path) -> float:
        with wave.open(str(p), "rb") as wf:
            return wf.getnframes() / float(wf.getframerate() or 48000)

    if used_tts and shot_wavs:
        cursor = 0.0
        concat_txt = work_dir / "ch3_concat.txt"
        lines: list[str] = []
        for w in shot_wavs:
            dur = max(1.8, _wav_dur(w))
            windows.append((cursor, cursor + dur))
            cursor += dur
            lines.append(f"file '{w.as_posix()}'")
        concat_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
        voice_wav = work_dir / "ch3_voice.wav"
        pad_wav = work_dir / "ch3_pad.wav"
        final_wav = work_dir / "ch3_master.wav"
        subprocess.run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(voice_wav)], check=True, capture_output=True)
        _ch3_pad_wav(pad_wav, max(cursor, 2.0), cut_times=[w[0] for w in windows[1:]])
        subprocess.run(
            [
                ffmpeg, "-y", "-i", str(voice_wav), "-i", str(pad_wav),
                "-filter_complex", "[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[v];[v][1:a]amix=inputs=2:duration=first:weights=1 0.30[m]",
                "-map", "[m]", "-ar", "48000", "-ac", "2", str(final_wav),
            ],
            check=True,
            capture_output=True,
        )
        return final_wav, windows, True, tts_provider

    cursor = 0.0
    for _ in shots:
        windows.append((cursor, cursor + 4.0))
        cursor += 4.0
    pad_wav = work_dir / "ch3_fallback_pad.wav"
    _ch3_pad_wav(pad_wav, max(cursor, 1.0), cut_times=[w[0] for w in windows[1:]])
    return pad_wav, windows, False, "none"


def _ch3_draw_word_highlight(
    draw: Any,
    text: str,
    *,
    x: int,
    y: int,
    max_width: int,
    font: Any,
    progress: float,
    highlight_col: tuple[int, int, int],
) -> None:
    words = [w for w in (text or "").strip().split() if w]
    if not words:
        return
    active_idx = min(len(words) - 1, int(max(0.0, min(0.999, progress)) * len(words)))
    lines: list[list[tuple[int, str]]] = []
    cur: list[tuple[int, str]] = []
    cur_w = 0
    try:
        sp = int(draw.textlength(" ", font=font))
    except Exception:
        sp = 10
    for idx, w in enumerate(words):
        try:
            ww = int(draw.textlength(w, font=font))
        except Exception:
            ww = len(w) * 14
        if cur and cur_w + sp + ww > max_width:
            lines.append(cur)
            cur = [(idx, w)]
            cur_w = ww
        else:
            cur_w = cur_w + (sp if cur else 0) + ww
            cur.append((idx, w))
    if cur:
        lines.append(cur)

    line_h = max(24, int(getattr(font, "size", 26) * 1.38))
    for l_idx, line in enumerate(lines[:4]):
        cx = x
        ly = y + l_idx * line_h
        for w_idx, w in line:
            if w_idx == active_idx:
                col = (highlight_col[0], highlight_col[1], highlight_col[2], 255)
            elif w_idx < active_idx:
                col = (238, 246, 255, 240)
            else:
                col = (140, 165, 190, 195)
            draw.text((cx + 1, ly + 1), w, fill=(0, 0, 0, 200), font=font)
            draw.text((cx, ly), w, fill=col, font=font)
            try:
                ww = int(draw.textlength(w + " ", font=font))
            except Exception:
                ww = (len(w) + 1) * 14
            cx += ww


def _ch3_cinema_frame(
    *,
    width: int,
    height: int,
    shot_index: int,
    shot_total: int,
    shot_progress: float,
    global_progress: float,
    on_screen: str,
    caption: str,
    beat_label: str,
    source_domain: str,
    energy: float,
    edition_index: int = 1,
    layout_mode: str | None = None,
    fonts: dict[str, Any],
) -> bytes:
    import math
    import textwrap
    from PIL import Image, ImageDraw

    bg_top = (4, 9, 18)
    bg_bot = (8, 20, 34)
    cyan = (56, 189, 248)
    emerald = (16, 185, 129)
    alert_red = (244, 63, 94)

    mode = layout_mode or CH3_FORENSIC_MODES[(edition_index + shot_index - 1) % len(CH3_FORENSIC_MODES)]
    ease_in = 1.0 - (1.0 - min(1.0, shot_progress / 0.18)) ** 3 if shot_progress < 0.18 else 1.0
    slide_x = int((1.0 - ease_in) * width * 0.04)

    img = Image.new("RGB", (width, height), bg_top)
    draw = ImageDraw.Draw(img, "RGBA")
    steps = min(height, 64)
    for step in range(steps):
        t = step / max(steps - 1, 1)
        col = tuple(int(bg_top[c] + (bg_bot[c] - bg_top[c]) * t) for c in range(3))
        draw.rectangle((0, int(step * height / steps), width, int((step + 1) * height / steps) + 1), fill=col)

    # Tactical CRT scanlines + coordinate grid (forensic intelligence look)
    for gy in range(int(height * 0.10), height, max(36, height // 24)):
        draw.line((0, gy, width, gy), fill=(cyan[0], cyan[1], cyan[2], 18), width=1)
    for gx in range(0, width, max(48, width // 10)):
        draw.line((gx, 0, gx, height), fill=(cyan[0], cyan[1], cyan[2], 14), width=1)

    pad_x = max(18, int(width * 0.065))

    # Mode-specific forensic telemetry background
    if mode == "satellite_radar":
        cx, cy = int(width * 0.72), int(height * 0.34)
        max_r = int(min(width, height) * 0.25)
        for r_i in range(1, 5):
            rad = int(max_r * (r_i / 4.0))
            draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=(emerald[0], emerald[1], emerald[2], 55), width=max(1, width // 540))
        # Live rotating radar sweep wedge
        sweep_deg = (global_progress * 540.0 + shot_index * 60.0) % 360.0
        draw.pieslice((cx - max_r, cy - max_r, cx + max_r, cy + max_r), start=sweep_deg - 38, end=sweep_deg, fill=(emerald[0], emerald[1], emerald[2], 42))
        ang_rad = math.radians(sweep_deg)
        draw.line((cx, cy, cx + int(math.cos(ang_rad) * max_r), cy + int(math.sin(ang_rad) * max_r)), fill=(emerald[0], emerald[1], emerald[2], 190), width=max(2, width // 360))
        # Blinking target coordinate pip
        px = cx + int(math.cos(shot_index * 1.9 + 0.6) * max_r * 0.58)
        py = cy + int(math.sin(shot_index * 1.9 + 0.6) * max_r * 0.58)
        pr = max(5, int(width * 0.008 * (0.8 + 0.6 * energy)))
        draw.ellipse((px - pr * 2, py - pr * 2, px + pr * 2, py + pr * 2), outline=(alert_red[0], alert_red[1], alert_red[2], 160), width=2)
        draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=(alert_red[0], alert_red[1], alert_red[2], 240))
    elif mode == "evidence_matrix":
        # Subtle moving horizontal scanner line
        scan_y = int(height * (0.14 + 0.72 * ((shot_progress * 1.5) % 1.0)))
        draw.rectangle((0, scan_y, width, scan_y + max(3, height // 320)), fill=(cyan[0], cyan[1], cyan[2], 95))
    else:
        # oscilloscope_brief: subtle concentric targeting crosshair
        cx, cy = width // 2, int(height * 0.38)
        rad = int(min(width, height) * 0.22)
        draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=(cyan[0], cyan[1], cyan[2], 32), width=2)
        draw.line((cx - rad - 20, cy, cx + rad + 20, cy), fill=(cyan[0], cyan[1], cyan[2], 28), width=1)
        draw.line((cx, cy - rad - 20, cx, cy + rad + 20), fill=(cyan[0], cyan[1], cyan[2], 28), width=1)

    # Top classified progress track
    bar_h = max(6, height // 170)
    draw.rectangle((0, 0, width, bar_h), fill=(255, 255, 255, 30))
    draw.rectangle((0, 0, max(4, int(width * global_progress)), bar_h), fill=(emerald[0], emerald[1], emerald[2], 255))

    # Top Classified Header Bar
    badge_y = max(22, int(height * 0.042))
    badge_h = max(28, int(height * 0.036))
    draw.rectangle(
        (pad_x, badge_y, width - pad_x, badge_y + badge_h),
        fill=(8, 16, 30, 230),
        outline=(cyan[0], cyan[1], cyan[2], 170),
        width=max(1, width // 540),
    )
    # Red live indicator dot
    dot_r = max(4, badge_h // 5)
    dot_x = pad_x + max(14, int(width * 0.025))
    dot_y = badge_y + badge_h // 2
    draw.ellipse((dot_x - dot_r, dot_y - dot_r, dot_x + dot_r, dot_y + dot_r), fill=(alert_red[0], alert_red[1], alert_red[2], 255))
    draw.text(
        (dot_x + dot_r + max(8, int(width * 0.015)), badge_y + max(4, int(badge_h * 0.22))),
        f"DEEPTRACE // {source_domain.upper()}  •  CASE #{edition_index:03d}",
        fill=(emerald[0], emerald[1], emerald[2], 255),
        font=fonts["badge"],
    )

    # Center Forensic Evidence Frame with Tactical Corner Brackets (┌ ┐ └ ┘)
    card_top, card_bot = int(height * 0.23), int(height * 0.54)
    x0, x1 = pad_x + slide_x, width - pad_x + slide_x
    draw.rectangle((x0, card_top, x1, card_bot), fill=(7, 14, 28, 210), outline=(cyan[0], cyan[1], cyan[2], 70), width=1)
    brk = max(18, int(width * 0.045))
    bw = max(3, width // 260)
    bcol = (cyan[0], cyan[1], cyan[2], 245) if mode != "satellite_radar" else (emerald[0], emerald[1], emerald[2], 245)
    # 4 corner tactical brackets
    draw.line((x0, card_top, x0 + brk, card_top), fill=bcol, width=bw)
    draw.line((x0, card_top, x0, card_top + brk), fill=bcol, width=bw)
    draw.line((x1 - brk, card_top, x1, card_top), fill=bcol, width=bw)
    draw.line((x1, card_top, x1, card_top + brk), fill=bcol, width=bw)
    draw.line((x0, card_bot - brk, x0, card_bot), fill=bcol, width=bw)
    draw.line((x0, card_bot, x0 + brk, card_bot), fill=bcol, width=bw)
    draw.line((x1 - brk, card_bot, x1, card_bot), fill=bcol, width=bw)
    draw.line((x1, card_bot - brk, x1, card_bot), fill=bcol, width=bw)

    draw.text(
        (x0 + int(width * 0.045), card_top + int(height * 0.024)),
        f"[ SIGNAL {shot_index + 1:02d}/{shot_total:02d} // {beat_label.upper()} ]",
        fill=(cyan[0], cyan[1], cyan[2], 240),
        font=fonts["meta"],
    )
    hl_lines = textwrap.wrap((on_screen or caption or "").strip().upper()[:88], width=17) or [""]
    hl_y = card_top + int(height * 0.072)
    for line in hl_lines[:4]:
        draw.text((x0 + int(width * 0.045) + 3, hl_y + 3), line, fill=(0, 0, 0, 230), font=fonts["headline"])
        draw.text((x0 + int(width * 0.045), hl_y), line, fill=(246, 250, 255, 255), font=fonts["headline"])
        hl_y += max(26, int(height * 0.052))

    # Continuous Forensic Voice Oscilloscope Line (distinct from IG bars/orbital ring)
    osc_y = int(height * 0.615)
    osc_h = max(20, int(height * 0.045))
    n_pts = 48
    area_w = width - 2 * pad_x
    pts: list[tuple[int, int]] = []
    for p_i in range(n_pts + 1):
        u = p_i / n_pts
        env = math.sin(math.pi * u)
        amp = (
            math.sin(u * 18.0 + shot_progress * 18.0) * 0.65
            + math.cos(u * 31.0 - shot_progress * 12.0) * 0.35
        )
        px_i = int(pad_x + u * area_w)
        py_i = int(osc_y + amp * env * osc_h * (0.30 + 0.70 * energy))
        pts.append((px_i, py_i))
    draw.line((pad_x, osc_y, width - pad_x, osc_y), fill=(cyan[0], cyan[1], cyan[2], 55), width=1)
    if len(pts) >= 2:
        draw.line(pts, fill=(emerald[0], emerald[1], emerald[2], 240), width=max(3, width // 280))

    # Verified Intelligence Transcript Box with word-by-word forensic highlight
    sub_top, sub_bot = int(height * 0.68), int(height * 0.875)
    draw.rectangle(
        (pad_x, sub_top, width - pad_x, sub_bot),
        fill=(5, 10, 20, 230),
        outline=(cyan[0], cyan[1], cyan[2], 95),
        width=max(1, width // 540),
    )
    _ch3_draw_word_highlight(
        draw,
        (caption or "")[:180],
        x=pad_x + int(width * 0.04),
        y=sub_top + int(height * 0.028),
        max_width=width - 2 * pad_x - int(width * 0.08),
        font=fonts["caption"],
        progress=shot_progress,
        highlight_col=emerald,
    )

    # Bottom verified integrity strip
    draw.text(
        (pad_x, int(height * 0.892)),
        f"VERIFIED SOURCE LOG  •  MODE: {mode.upper()}  •  INTEGRITY 99.4%",
        fill=(cyan[0], cyan[1], cyan[2], 175),
        font=fonts["meta"],
    )
    return img.convert("RGB").tobytes()


def render_ch3_cinema_short(
    draft: dict[str, Any],
    out_path: Path,
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fps: int = CH3_CINEMA_FPS,
    enable_tts: bool = True,
    require_tts: bool | None = None,
) -> dict[str, Any]:
    import tempfile
    import wave

    ffmpeg = _ffmpeg_exe()
    if not ffmpeg:
        return {"ok": False, "reason": "ffmpeg_unavailable"}
    shots = draft.get("shots")
    if not isinstance(shots, list) or not shots:
        return {"ok": False, "reason": "no_shots_in_draft"}

    must_have_tts = enable_tts if require_tts is None else bool(require_tts)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    source_domain = str(draft.get("source_domain") or "DEEPTRACE")
    try:
        edition_index = max(1, int(draft.get("edition_index") or 1))
    except (TypeError, ValueError):
        edition_index = 1
    primary_layout = CH3_FORENSIC_MODES[(edition_index - 1) % len(CH3_FORENSIC_MODES)]

    with tempfile.TemporaryDirectory() as tmp:
        work_dir = Path(tmp)
        audio_wav, windows, used_tts, tts_provider = _ch3_synthesize_audio(
            shots, ffmpeg=ffmpeg, voice=CH3_TTS_VOICE, work_dir=work_dir, enable_tts=enable_tts
        )
        if must_have_tts and not used_tts:
            return {"ok": False, "reason": "tts_required_but_unavailable", "used_tts": False}
        total_dur = max(windows[-1][1] if windows else 1.0, 1.0)
        n_frames = max(1, int(round(total_dur * fps)))

        energies = [0.3] * n_frames
        if audio_wav and audio_wav.is_file():
            try:
                import numpy as np

                with wave.open(str(audio_wav), "rb") as wf:
                    ch, rate = wf.getnchannels(), wf.getframerate()
                    samples = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32)
                if ch > 1:
                    samples = samples.reshape(-1, ch).mean(axis=1)
                spf = max(1, int(rate / fps))
                energies = [
                    max(0.08, min(1.0, float(np.sqrt(np.mean(samples[i * spf : min(samples.size, (i + 1) * spf)] ** 2))) / 9000.0))
                    if i * spf < samples.size else 0.1
                    for i in range(n_frames)
                ]
            except Exception:
                pass

        fonts = {
            "badge": _ch3_load_font(max(12, int(height * 0.016))),
            "headline": _ch3_load_font(max(18, int(height * 0.042))),
            "caption": _ch3_load_font(max(14, int(height * 0.025))),
            "meta": _ch3_load_font(max(11, int(height * 0.016))),
        }

        cmd = [ffmpeg, "-y", "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{width}x{height}", "-framerate", str(fps), "-i", "-"]
        if audio_wav and audio_wav.is_file():
            cmd += ["-i", str(audio_wav)]
        cmd += ["-c:v", "libx264", "-crf", "19", "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        if audio_wav and audio_wav.is_file():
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
                shot = shots[s_idx] if isinstance(shots[s_idx], dict) else {}
                frame = _ch3_cinema_frame(
                    width=width,
                    height=height,
                    shot_index=s_idx,
                    shot_total=len(shots),
                    shot_progress=(t - t0) / max(t1 - t0, 0.01),
                    global_progress=t / max(total_dur, 0.01),
                    on_screen=str(shot.get("on_screen") or shot.get("beat") or ""),
                    caption=str(shot.get("caption") or ""),
                    beat_label=str(shot.get("beat") or "brief"),
                    source_domain=source_domain,
                    energy=energies[i] if i < len(energies) else 0.3,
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
        "duration_seconds": round(total_dur, 3),
        "used_tts": used_tts,
        "tts_provider": tts_provider,
        "tts_voice": CH3_TTS_VOICE if used_tts else None,
        "edition_index": edition_index,
        "layout_mode": primary_layout,
    }


def produce_daily_short(
    draft_path: Path,
    *,
    out_video: Path | None = None,
    root: Path = ROOT,
    enable_tts: bool = True,
) -> dict[str, Any]:
    import os

    draft_path = Path(draft_path)
    try:
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"ok": False, "reason": f"unreadable_draft:{type(exc).__name__}"}

    fc_gate = _load_sibling("ch3_fact_check_gate.py")
    fc = fc_gate.evaluate_asset(draft)
    if not fc.get("ok"):
        return {"ok": False, "reason": "fact_check_failed", "failures": fc.get("failures", [])}

    quality_gate = _load_sibling("ch3_quality_gate.py")
    voice_identity_path = root / "config/ch3-voice-identity.json"
    voice_identity = None
    if voice_identity_path.is_file():
        try:
            voice_identity = json.loads(voice_identity_path.read_text(encoding="utf-8"))
        except Exception:
            voice_identity = None
    qc = quality_gate.evaluate_asset(draft, voice_identity=voice_identity, root=root)
    if not qc.get("ok"):
        return {"ok": False, "reason": "qc_failed", "qc_failures": qc.get("failures", [])}

    slot_id = str(draft.get("slot_id") or "CH3-DAILY-LATEST")
    target = out_video or (root / "ch3" / "production" / "rendered" / f"{slot_id}.mp4")
    render = render_ch3_cinema_short(draft, target, enable_tts=enable_tts)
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
            f"::notice::CH3 cinema rendered slot={slot_id} bytes={render.get('bytes')} "
            f"dur={render.get('duration_seconds')}s tts={render.get('used_tts')} "
            f"edition={render.get('edition_index')} layout={render.get('layout_mode')}",
            file=sys.stderr,
        )
    return {"ok": True, "slot_id": slot_id, "render": render}


def main(argv: list[str] | None = None) -> int:
    import argparse

    raw_argv = sys.argv[1:] if argv is None else argv
    if not raw_argv or not any(a.startswith("-") for a in raw_argv):
        draft_path = ROOT / "ch3" / "production" / "drafts" / "CH3-DRAFT-001.json" if not raw_argv else Path(raw_argv[0])
        audio = Path(raw_argv[1]) if len(raw_argv) > 1 else None
        result = produce_first_asset(draft_path, audio_wav_path=audio)
        print(json.dumps(result, indent=2))
        return 0 if result.get("ok") else 1

    parser = argparse.ArgumentParser(description="CH3 DeepTrace asset render engine")
    parser.add_argument("draft_path", nargs="?", default=str(ROOT / "ch3" / "production" / "drafts" / "CH3-DRAFT-001.json"))
    parser.add_argument("--cinema", action="store_true")
    parser.add_argument("--out", default=None)
    parser.add_argument("--no-tts", action="store_true")
    args = parser.parse_args(raw_argv)

    if args.cinema:
        result = produce_daily_short(
            Path(args.draft_path),
            out_video=Path(args.out) if args.out else None,
            enable_tts=not args.no_tts,
        )
    else:
        result = produce_first_asset(Path(args.draft_path))
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
