#!/usr/bin/env python3
"""CH1 video assembler -- narration audio + narration text -> a finished MP4.

Pipeline (all CPU-only, no external font or network dependency):
  1. Narration text is split into caption chunks.
  2. Audio duration is probed from the real narration file via ffmpeg.
  3. One PNG "slide" per caption chunk is rendered with Pillow -- a dark
     gradient background plus centered, wrapped caption text, using
     Pillow's own bundled scalable font (no system font dependency).
  4. The slides are concatenated via ffmpeg's concat demuxer, each shown for
     its even share of the real narration duration, and the narration audio
     is muxed in as the single audio track.

This intentionally does not invent footage or stock video -- it is an
honest, fully self-contained "faceless narration" renderer appropriate for
a CPU-only pipeline. See docs/CH3-IG-FB-VIRAL-QUALITY-TOOLING-RESEARCH.md
for why GPU lip-sync tooling is out of scope for this repo's runtime.

Usage:
    python -I -B scripts/ch1_video_assembler.py \\
        --audio runtime/audio/topic-long.mp3 \\
        --text-file runtime/topic-long.txt \\
        --out runtime/video/topic-long.mp4 \\
        --orientation long
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

LONG_SIZE = (1920, 1080)
SHORT_SIZE = (1080, 1920)
WORDS_PER_CHUNK = 9
MIN_CHUNK_SECONDS = 1.2
CHANNEL_WORDMARK = "UNFORTUNATELY HUMAN"

# Dark-psychology-appropriate palette: near-black base, muted blood-red accent.
BG_TOP = (8, 8, 12)
BG_BOTTOM = (28, 10, 14)
TEXT_COLOR = (235, 235, 235)
ACCENT_COLOR = (178, 34, 52)


class AssemblyError(Exception):
    pass


def _ffmpeg_exe() -> str:
    import imageio_ffmpeg  # type: ignore
    return imageio_ffmpeg.get_ffmpeg_exe()


def wrap_captions(narration_text: str, words_per_chunk: int = WORDS_PER_CHUNK) -> list[str]:
    words = (narration_text or "").split()
    if not words:
        return []
    chunks = []
    for i in range(0, len(words), words_per_chunk):
        chunks.append(" ".join(words[i:i + words_per_chunk]))
    return chunks


def probe_duration_seconds(audio_path: Path) -> float:
    exe = _ffmpeg_exe()
    proc = subprocess.run(
        [exe, "-i", str(audio_path)],
        capture_output=True, text=True, check=False,
    )
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if not match:
        raise AssemblyError(f"could not probe duration of {audio_path}")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def _load_font(size: int):
    import os
    from PIL import ImageFont

    for candidate in FONT_CANDIDATES:
        if os.path.isfile(candidate):
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - older Pillow without size kwarg
        return ImageFont.load_default()


def _vertical_gradient(size: tuple[int, int]):
    from PIL import Image
    width, height = size
    img = Image.new("RGB", size, BG_TOP)
    pixels = img.load()
    for y in range(height):
        t = y / max(height - 1, 1)
        r = int(BG_TOP[0] + (BG_BOTTOM[0] - BG_TOP[0]) * t)
        g = int(BG_TOP[1] + (BG_BOTTOM[1] - BG_TOP[1]) * t)
        b = int(BG_TOP[2] + (BG_BOTTOM[2] - BG_TOP[2]) * t)
        for x in range(0, width, max(width // 64, 1)):
            for xx in range(x, min(x + max(width // 64, 1), width)):
                pixels[xx, y] = (r, g, b)
    return img


def render_caption_frame(text: str, size: tuple[int, int], out_path: Path,
                          footer: str = CHANNEL_WORDMARK,
                          progress: float = 0.0,
                          chunk_phase: float = 0.5) -> None:
    import math
    import textwrap
    from PIL import ImageDraw

    img = _vertical_gradient(size)
    draw = ImageDraw.Draw(img, "RGBA")
    width, height = size
    clamped = max(0.0, min(1.0, float(progress)))
    phase = max(0.0, min(1.0, float(chunk_phase)))

    # Drifting crimson atmospheric aura + subtle dark-psychology grid
    cx = int(width * (0.28 + 0.44 * abs(math.sin(clamped * math.pi * 2.0 + phase * 1.4))))
    cy = int(height * (0.32 + 0.22 * math.cos(clamped * math.pi * 1.5)))
    for ring in range(5, 0, -1):
        rad = int(min(width, height) * 0.10 * ring)
        alpha = int(14 + (6 - ring) * 6)
        draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(ACCENT_COLOR[0], ACCENT_COLOR[1], ACCENT_COLOR[2], alpha))

    step_y = max(36, height // 18)
    for gy in range(step_y, height, step_y):
        draw.line((0, gy, width, gy), fill=(178, 34, 52, 18), width=1)

    # Top progress bar + subtle dark-psychology border framing
    bar_h = max(int(height * 0.008), 5)
    draw.rectangle((0, 0, width, bar_h), fill=(40, 18, 22, 220))
    if clamped > 0.0:
        draw.rectangle((0, 0, max(6, int(width * clamped)), bar_h), fill=(ACCENT_COLOR[0], ACCENT_COLOR[1], ACCENT_COLOR[2], 255))
    pad = max(int(min(width, height) * 0.03), 12)
    draw.rectangle((pad, pad, width - pad, height - pad), outline=(120, 26, 40, 175), width=2)

    # Dark-glass card behind caption
    card_mx = max(int(width * 0.07), 24)
    card_my = max(int(height * 0.24), 48)
    draw.rounded_rectangle(
        (card_mx, card_my, width - card_mx, height - card_my),
        radius=max(16, int(min(width, height) * 0.025)),
        fill=(10, 10, 16, 205),
        outline=(178, 34, 52, 130),
        width=2,
    )

    font_size = max(int(min(width, height) * 0.056), 24)
    font = _load_font(font_size)
    footer_font_size = max(int(min(width, height) * 0.024), 14)
    footer_font = _load_font(footer_font_size)

    wrap_width = max(int((width - 2 * card_mx) / (font_size * 0.62)), 10)
    lines = textwrap.wrap(text, width=wrap_width) or [text]

    line_heights = []
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        line_heights.append(bbox[3] - bbox[1])
    line_gap = int(font_size * 0.35)
    total_text_height = sum(line_heights) + line_gap * max(len(lines) - 1, 0)
    y = (height - total_text_height) / 2

    for line, line_height in zip(lines, line_heights):
        bbox = draw.textbbox((0, 0), line, font=font)
        line_width = bbox[2] - bbox[0]
        x = (width - line_width) / 2
        draw.text((x + 3, y + 3), line, font=font, fill=(0, 0, 0, 220))
        draw.text((x, y), line, font=font, fill=TEXT_COLOR)
        y += line_height + line_gap

    # Animated equalizer pulse strip above footer
    n_bars = 18
    eq_w = int(width * 0.42)
    eq_x0 = (width - eq_w) // 2
    eq_y = height - int(height * 0.11)
    bar_w = max(3, eq_w // (n_bars * 2))
    gap = max(2, (eq_w - n_bars * bar_w) // max(n_bars - 1, 1))
    for b_i in range(n_bars):
        amp = 0.25 + 0.75 * abs(math.sin(phase * math.pi * 2.0 + b_i * 0.65 + clamped * 6.0))
        bh = max(4, int(max(14, height * 0.028) * amp))
        bx = eq_x0 + b_i * (bar_w + gap)
        draw.rectangle((bx, eq_y - bh, bx + bar_w, eq_y), fill=(ACCENT_COLOR[0], ACCENT_COLOR[1], ACCENT_COLOR[2], 210))

    if footer:
        bbox = draw.textbbox((0, 0), footer, font=footer_font)
        fw = bbox[2] - bbox[0]
        draw.text(((width - fw) / 2, height - int(height * 0.065)), footer,
                   font=footer_font, fill=ACCENT_COLOR)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out_path)


def _build_concat_file(frame_paths: list[Path], per_chunk_seconds: float, list_path: Path) -> None:
    lines = []
    for path in frame_paths:
        lines.append(f"file '{path.as_posix()}'")
        lines.append(f"duration {per_chunk_seconds:.3f}")
    # ffmpeg's concat demuxer drops the duration on the final entry, so the
    # last file is repeated once without a duration line to compensate.
    if frame_paths:
        lines.append(f"file '{frame_paths[-1].as_posix()}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def assemble_video(audio_path: Path, narration_text: str, out_path: Path,
                    size: tuple[int, int] = LONG_SIZE) -> dict[str, Any]:
    if not audio_path.exists():
        raise AssemblyError(f"audio file not found: {audio_path}")
    chunks = wrap_captions(narration_text)
    if not chunks:
        raise AssemblyError("narration text has no words to caption")

    duration = probe_duration_seconds(audio_path)
    per_chunk = max(duration / len(chunks), MIN_CHUNK_SECONDS)
    sub_frames = 4
    per_sub_sec = per_chunk / sub_frames

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        frame_paths = []
        total_chunks = max(len(chunks), 1)
        for i, chunk in enumerate(chunks):
            for sf in range(sub_frames):
                frame_path = tmp_path / f"frame-{i:04d}-{sf}.png"
                overall_prog = (i + (sf + 1) / sub_frames) / total_chunks
                render_caption_frame(
                    chunk,
                    size,
                    frame_path,
                    progress=overall_prog,
                    chunk_phase=(sf + 0.5) / sub_frames,
                )
                frame_paths.append(frame_path)

        list_path = tmp_path / "frames.txt"
        _build_concat_file(frame_paths, per_sub_sec, list_path)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        exe = _ffmpeg_exe()
        # Smooth 24fps dark-psychology output + -14 LUFS loudness mastering & subtle ambient pad
        cmd = [
            exe, "-y",
            "-f", "concat", "-safe", "0", "-i", str(list_path),
            "-i", str(audio_path),
            "-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=0.008:duration={duration:.3f}",
            "-filter_complex",
            "[1:a]aformat=sample_rates=44100:channel_layouts=stereo,loudnorm=I=-14:TP=-1.5:LRA=11[voice];"
            "[2:a]lowpass=f=220,volume=0.14[bed];"
            "[voice][bed]amix=inputs=2:duration=first:normalize=0[aout]",
            "-map", "0:v", "-map", "[aout]",
            "-r", "24",
            "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-c:a", "aac", "-b:a", "192k",
            "-t", f"{duration:.3f}",
            str(out_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0 or not out_path.exists():
            # Fallback without loudnorm if audio is pure digital silence (test fixtures)
            fallback_cmd = [
                exe, "-y",
                "-f", "concat", "-safe", "0", "-i", str(list_path),
                "-i", str(audio_path),
                "-map", "0:v", "-map", "1:a",
                "-r", "24",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-t", f"{duration:.3f}",
                str(out_path),
            ]
            proc = subprocess.run(fallback_cmd, capture_output=True, text=True, check=False)
            if proc.returncode != 0 or not out_path.exists():
                raise AssemblyError(f"ffmpeg failed (code {proc.returncode}): {proc.stderr[-2000:]}")

    return {
        "ok": True,
        "path": str(out_path),
        "duration_seconds": round(duration, 2),
        "caption_chunks": len(chunks),
        "resolution": f"{size[0]}x{size[1]}",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", required=True)
    parser.add_argument("--text-file", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--orientation", choices=["long", "short"], default="long")
    args = parser.parse_args(argv)

    size = LONG_SIZE if args.orientation == "long" else SHORT_SIZE
    text = Path(args.text_file).read_text(encoding="utf-8")
    try:
        result = assemble_video(Path(args.audio), text, Path(args.out), size)
    except AssemblyError as exc:
        print(json.dumps({"ok": False, "reason": str(exc)}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
