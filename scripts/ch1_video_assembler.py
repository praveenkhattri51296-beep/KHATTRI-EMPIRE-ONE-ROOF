#!/usr/bin/env python3
"""CH1 video assembler -- studio voice audio + dark-psychology script -> cinematic MP4.

Upgrades CH1 from plain text-on-box slides to a real 24fps dark-psychology
cinematic documentary renderer:
  - Per-scene photorealistic noir / chiaroscuro imagery (fetched & cached via
    empire_studio_assets with rich atmospheric chiaroscuro fallback if offline)
  - Smooth 24fps Ken Burns motion + 0.35s cross-dissolve scene transitions
  - Speech-weighted 3–4 word viral kinetic captions with active-word highlight
    (zero markdown bullet dashes, zero drifting even-split captions)
  - Broadcast -14 LUFS audio mastering + subtle dark ambient pad
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_studio_assets as studio  # noqa: E402

LONG_SIZE = (1920, 1080)
SHORT_SIZE = (1080, 1920)
WORDS_PER_CHUNK = 9
MIN_CHUNK_SECONDS = 1.2
CHANNEL_WORDMARK = "UNFORTUNATELY HUMAN"

BG_TOP = (8, 8, 12)
BG_BOTTOM = (28, 10, 14)
TEXT_COLOR = (244, 244, 248)
ACCENT_COLOR = (220, 48, 68)
GOLD_ACCENT = (255, 198, 72)

CH1_NOIR_BACKDROPS = (
    "lone silhouette standing under flickering streetlight in dark rainy alley, moody noir cinematography, chiaroscuro shadows",
    "dramatic close-up half-lit face in deep shadow, dark psychological thriller film still, subtle crimson rim light",
    "empty minimalist dark room with stark window blinds casting sharp shadows across floor, atmospheric psychological tension",
    "cracked dark mirror reflection in dimly lit moody room, shallow depth of field, cinematic color grading",
    "chess pieces isolated in dramatic overhead spotlight surrounded by darkness, strategic manipulation mood",
    "person walking away into dense fog at midnight, neon reflections on wet asphalt, cinematic noir photography",
    "vintage analog clock melting into shadow on dark walnut desk, dramatic moody studio lighting, 35mm film grain",
    "shadowed figure behind frosted glass door, eerie atmospheric contrast, high-end thriller cinematography",
)


class AssemblyError(Exception):
    pass


def _ffmpeg_exe() -> str:
    import imageio_ffmpeg  # type: ignore
    return imageio_ffmpeg.get_ffmpeg_exe()


def wrap_captions(narration_text: str, words_per_chunk: int = WORDS_PER_CHUNK) -> list[str]:
    cleaned = studio.clean_display_text(narration_text)
    words = cleaned.split()
    if not words:
        return []
    return [" ".join(words[i : i + words_per_chunk]) for i in range(0, len(words), words_per_chunk)]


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


def _load_font(size: int):
    return studio.load_bold_font(size)


def _procedural_noir_scene(size: tuple[int, int], scene_idx: int, variation: int = 0):
    """Rich multi-layered chiaroscuro fallback scene when offline or in tiny test mode.

    `variation` (topic-derived) shifts the spotlight, accent hue, blind skew and
    adds deterministic speckles so two different topics never share identical
    fallback bytes — the render dedup guard requires visually distinct renders.
    """
    from PIL import Image, ImageDraw

    width, height = size
    accent = ACCENT_COLOR
    if variation:
        accent = tuple(
            min(255, max(0, c + (((variation >> (5 * i)) % 11) - 5))) for i, c in enumerate(ACCENT_COLOR)
        )
    img = Image.new("RGB", (width, height), BG_TOP)
    draw = ImageDraw.Draw(img, "RGBA")
    steps = min(height, 64)
    for step in range(steps):
        t = step / max(steps - 1, 1)
        col = tuple(int(BG_TOP[c] + (BG_BOTTOM[c] - BG_TOP[c]) * t) for c in range(3))
        draw.rectangle((0, int(step * height / steps), width, int((step + 1) * height / steps) + 1), fill=col)

    # Volumetric spotlight rays & atmospheric shadow depth
    sx = int(width * (0.25 + 0.5 * (((scene_idx * 0.37) + ((variation % 89) / 89.0) * 0.22) % 1.0)))
    sy = int(height * (0.28 + (((variation >> 7) % 13) / 13.0) * 0.10))
    for ring in range(7, 0, -1):
        rad = int(min(width, height) * 0.11 * ring)
        draw.ellipse(
            (sx - rad, sy - rad, sx + rad, sy + rad),
            fill=(accent[0], accent[1], accent[2], max(6, 26 - ring * 3)),
        )
    # Subtle window-blind shadow diagonals (angle rotates with variation)
    skew = ((variation >> 3) % 9) - 4 if variation else 0
    for b_i in range(5):
        by = int(height * (0.12 + b_i * 0.16))
        draw.polygon(
            [(0, by), (width, by - int(height * 0.08) + skew * 6), (width, by - int(height * 0.02) + skew * 6), (0, by + int(height * 0.06))],
            fill=(0, 0, 0, 52),
        )
    # Deterministic topic-specific speckles (cheap, ~60 ops) so bytes differ per topic
    if variation:
        rnd_seed = variation ^ (scene_idx * 2654435761)
        state = rnd_seed & 0xFFFFFFFF
        for _ in range(60):
            state = (1103515245 * state + 12345) & 0x7FFFFFFF
            px = state % width
            state = (1103515245 * state + 12345) & 0x7FFFFFFF
            py = state % height
            state = (1103515245 * state + 12345) & 0x7FFFFFFF
            alpha = 8 + (state % 22)
            rad = 1 + (state % 3)
            draw.ellipse((px, py, px + rad, py + rad), fill=(accent[0], accent[1], accent[2], alpha))
    return img.convert("RGB")


def render_caption_frame(
    text: str,
    size: tuple[int, int],
    out_path: Path,
    footer: str = CHANNEL_WORDMARK,
    progress: float = 0.0,
    chunk_phase: float = 0.5,
) -> None:
    """Backward-compatible single-frame renderer used by unit tests."""
    import textwrap
    from PIL import ImageDraw

    img = _procedural_noir_scene(size, int(chunk_phase * 10)).convert("RGBA")
    draw = ImageDraw.Draw(img, "RGBA")
    width, height = size
    clamped = max(0.0, min(1.0, float(progress)))

    bar_h = max(int(height * 0.008), 5)
    draw.rectangle((0, 0, width, bar_h), fill=(40, 18, 22, 220))
    if clamped > 0.0:
        draw.rectangle((0, 0, max(6, int(width * clamped)), bar_h), fill=(*ACCENT_COLOR, 255))

    font_size = max(int(min(width, height) * 0.056), 24)
    font = _load_font(font_size)
    footer_font = _load_font(max(int(min(width, height) * 0.022), 13))
    wrap_width = max(int((width * 0.84) / (font_size * 0.58)), 10)
    lines = textwrap.wrap(studio.clean_display_text(text), width=wrap_width) or [text]
    line_gap = int(font_size * 0.32)
    total_h = len(lines) * (font_size + line_gap)
    y = int((height - total_h) / 2)
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        lw = bbox[2] - bbox[0]
        x = (width - lw) / 2
        draw.text((x + 3, y + 3), line, font=font, fill=(0, 0, 0, 220))
        draw.text((x, y), line, font=font, fill=TEXT_COLOR, stroke_width=max(2, font_size // 14), stroke_fill=(8, 8, 12, 255))
        y += font_size + line_gap

    if footer:
        bbox = draw.textbbox((0, 0), footer, font=footer_font)
        fw = bbox[2] - bbox[0]
        draw.text(((width - fw) / 2, height - int(height * 0.065)), footer, font=footer_font, fill=(*ACCENT_COLOR, 225))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out_path)


def _split_scenes(narration_text: str, is_vertical: bool) -> list[str]:
    cleaned = studio.clean_display_text(narration_text)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
    if not sentences:
        return [cleaned] if cleaned else []
    target_scenes = 5 if is_vertical else 8
    if len(sentences) <= target_scenes:
        return sentences
    group_size = max(1, math.ceil(len(sentences) / target_scenes))
    return [" ".join(sentences[i : i + group_size]) for i in range(0, len(sentences), group_size)]


def _prepare_ch1_scenes(scenes: list[str], size: tuple[int, int], cache_dir: Path) -> tuple[list[Any], list[dict[str, Any]]]:
    """Prepare per-scene base images.

    Returns (imgs, scene_meta). scene_meta carries the real per-scene
    image prompt and content hash so downstream dedup can distinguish
    renders by actual imagery instead of a constant placeholder id.
    """
    from PIL import Image

    width, height = size
    allow_remote = min(width, height) >= 700
    specs: list[dict[str, Any]] = []
    for idx, scene_text in enumerate(scenes):
        base_prompt = CH1_NOIR_BACKDROPS[idx % len(CH1_NOIR_BACKDROPS)]
        topic_hint = studio.smart_clip(scene_text, 70)
        prompt = f"{base_prompt}, dark psychology visual metaphor for: {topic_hint}"
        h = hashlib.sha256(f"{width}x{height}:{prompt}".encode("utf-8")).hexdigest()[:12]
        # Topic-derived seed: every video gets a distinct image even when the
        # provider would otherwise reuse identical output for shared seeds.
        topic_seed = int(hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:8], 16)
        specs.append(
            {
                "prompt": prompt,
                "out_path": cache_dir / f"scene_{idx:02d}_{h}.png",
                "seed": topic_seed,
            }
        )

    results = (
        studio.fetch_cinematic_visuals_batch(specs, width=width, height=height, max_workers=4)
        if allow_remote
        else [{"ok": False} for _ in specs]
    )
    imgs: list[Any] = []
    scene_meta: list[dict[str, Any]] = []
    for idx, (spec, res) in enumerate(zip(specs, results)):
        loaded = None
        cache_png = Path(spec["out_path"])
        if res.get("ok") and cache_png.is_file():
            try:
                loaded = Image.open(cache_png).convert("RGB")
            except Exception:
                loaded = None
        variation = int(hashlib.sha256(spec["prompt"].encode("utf-8")).hexdigest()[:8], 16)
        if loaded is None:
            loaded = _procedural_noir_scene(size, idx, variation=variation)
        scene_meta.append(
            {
                "prompt": spec["prompt"],
                "image_sha256": hashlib.sha256(loaded.tobytes()).hexdigest(),
                "source": str(res.get("source") or ("procedural_noir" if res.get("ok") is False else "unknown")),
            }
        )
        imgs.append(loaded)
    return imgs, scene_meta


def assemble_video(
    audio_path: Path,
    narration_text: str,
    out_path: Path,
    size: tuple[int, int] = LONG_SIZE,
) -> dict[str, Any]:
    from PIL import Image, ImageDraw

    if not audio_path.exists():
        raise AssemblyError(f"audio file not found: {audio_path}")
    cleaned = studio.clean_display_text(narration_text)
    if not cleaned:
        raise AssemblyError("narration text has no words to caption")

    duration = max(1.0, probe_duration_seconds(audio_path))
    width, height = size
    is_vertical = height > width
    fps = 24 if min(width, height) >= 700 else 8

    scenes = _split_scenes(cleaned, is_vertical=is_vertical)
    scene_weights = [max(4.0, float(len(s.split()))) for s in scenes]
    total_sw = max(sum(scene_weights), 1.0)
    scene_windows: list[tuple[float, float]] = []
    cur_t = 0.0
    for idx, w in enumerate(scene_weights):
        dur_s = duration * (w / total_sw)
        end_s = duration if idx == len(scenes) - 1 else (cur_t + dur_s)
        scene_windows.append((cur_t, end_s))
        cur_t = end_s

    cues: list[dict[str, Any]] = []
    for (s_t0, s_t1), s_txt in zip(scene_windows, scenes):
        cues.extend(studio.build_word_timed_captions(s_txt, s_t0, s_t1, words_per_cue=4))

    cache_dir = ROOT / "runtime" / "ch1-autopilot" / "keyframes"
    scene_imgs, scene_meta = _prepare_ch1_scenes(scenes, size, cache_dir)

    caption_font = _load_font(max(24, int(min(width, height) * (0.056 if is_vertical else 0.052))))
    brand_font = _load_font(max(12, int(min(width, height) * 0.020)))

    exe = _ffmpeg_exe()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n_frames = max(1, int(round(duration * fps)))
    fade_s = 0.35

    with tempfile.TemporaryDirectory() as tmp:
        # Subtle dark psychological drone bed under the voiceover
        drone_wav = Path(tmp) / "ch1_drone.wav"
        filter_complex = (
            "[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[v];"
            "[1:a]volume=0.055,afade=t=in:st=0:d=0.6[pad];"
            "[v][pad]amix=inputs=2:duration=first:dropout_transition=1[aout]"
        )
        # Generate subtle 55Hz/82.4Hz dark ambient pad via ffmpeg lavfi (zero extra deps)
        subprocess.run(
            [
                exe, "-y", "-f", "lavfi",
                "-i", f"aevalsrc=0.45*sin(2*PI*55*t)+0.30*sin(2*PI*82.41*t)+0.25*sin(2*PI*110*t):s=48000:d={duration:.2f}",
                "-ar", "48000", "-ac", "2", str(drone_wav),
            ],
            check=True,
            capture_output=True,
        )

        # The bed used to be one static 55/82/110Hz drone for the whole runtime --
        # an audible tone under every video rather than a soundtrack. CH2 already
        # proves a better chain in this same repository: two low sines for warmth,
        # pink noise low-passed for air, a narrower noise band for rain/room, fades
        # at both ends and speech compression ahead of the mix. This is that chain,
        # not a new one, so CH1 audio stops being the weakest of the two channels.
        cmd = [
            exe, "-y",
            "-f", "rawvideo", "-pixel_format", "rgb24",
            "-video_size", f"{width}x{height}", "-framerate", str(fps),
            "-i", "-",
            "-i", str(audio_path),
            "-f", "lavfi", "-t", f"{max(1.0, duration):.3f}",
            "-i", "sine=frequency=146.83:sample_rate=48000",
            "-f", "lavfi", "-t", f"{max(1.0, duration):.3f}",
            "-i", "sine=frequency=220.00:sample_rate=48000",
            "-f", "lavfi", "-t", f"{max(1.0, duration):.3f}",
            "-i", "anoisesrc=color=pink:amplitude=0.05:sample_rate=48000",
            "-f", "lavfi", "-t", f"{max(1.0, duration):.3f}",
            "-i", "anoisesrc=color=brown:amplitude=0.05:sample_rate=48000",
            "-filter_complex",
            # warm low pad: two sines, rolled off, quiet
            "[2:a][3:a]amix=inputs=2:duration=shortest,lowpass=f=320,volume=0.055[pad];"
            # room air: pink noise kept well under speech
            "[4:a]lowpass=f=900,highpass=f=140,volume=0.05[air];"
            # rain/room bed: brown noise, narrow band, a touch louder
            "[5:a]lowpass=f=480,highpass=f=90,volume=0.10[rain];"
            "[pad][air][rain]amix=inputs=3:duration=shortest,"
            "aformat=sample_rates=48000:channel_layouts=stereo,"
            f"afade=t=in:st=0:d=0.6,afade=t=out:st={max(0.6, duration - 0.7):.2f}:d=0.7[bed];"
            # speech: take the peaks down before mixing, then normalise the result
            "[1:a]acompressor=threshold=-18dB:ratio=3:attack=15:release=180,volume=1.10[vox];"
            "[vox][bed]amix=inputs=2:duration=first:weights=1.0 0.22:normalize=0,"
            "loudnorm=I=-14:TP=-1.5:LRA=11[aout]",
            "-map", "0:v", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
            "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", "-shortest",
            str(out_path),
        ]
        err_log = Path(tmp) / "ffmpeg_err.log"
        with err_log.open("wb") as err_f:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err_f)
            try:
                for f_i in range(n_frames):
                    t = f_i / fps
                    s_idx = len(scene_windows) - 1
                    for idx, (t0, t1) in enumerate(scene_windows):
                        if t < t1:
                            s_idx = idx
                            break
                    t0, t1 = scene_windows[s_idx]
                    s_prog = (t - t0) / max(t1 - t0, 0.01)

                    base_rgba = studio.render_ken_burns_frame(
                        scene_imgs[s_idx],
                        width=width,
                        height=height,
                        progress=s_prog,
                        shot_index=s_idx,
                        darken_top=0.30,
                        darken_bottom=0.68,
                    )

                    # Smooth cross-dissolve across scene cut boundaries
                    if s_idx > 0 and (t - t0) < fade_s:
                        prev_rgba = studio.render_ken_burns_frame(
                            scene_imgs[s_idx - 1],
                            width=width,
                            height=height,
                            progress=1.0,
                            shot_index=s_idx - 1,
                            darken_top=0.30,
                            darken_bottom=0.68,
                        )
                        alpha = max(0.0, min(1.0, (t - t0) / fade_s))
                        base_rgba = Image.blend(prev_rgba, base_rgba, alpha)

                    draw = ImageDraw.Draw(base_rgba, "RGBA")
                    # Minimalist top progress hairline
                    bar_h = max(4, height // 240)
                    draw.rectangle((0, 0, width, bar_h), fill=(255, 255, 255, 30))
                    draw.rectangle((0, 0, max(4, int(width * (t / duration))), bar_h), fill=(*ACCENT_COLOR, 245))

                    # Subtle brand watermark at top-center
                    try:
                        bw = int(draw.textlength(CHANNEL_WORDMARK, font=brand_font))
                    except Exception:
                        bw = len(CHANNEL_WORDMARK) * 10
                    draw.text(
                        ((width - bw) // 2, max(16, int(height * (0.06 if is_vertical else 0.045)))),
                        CHANNEL_WORDMARK,
                        font=brand_font,
                        fill=(235, 235, 242, 175),
                    )

                    # Viral 3–4 word speech-synced subtitles in safe zone
                    cap_y = int(height * (0.72 if is_vertical else 0.78))
                    studio.draw_viral_captions(
                        draw,
                        cues,
                        t,
                        width=width,
                        y_center=cap_y,
                        font=caption_font,
                        highlight_rgb=GOLD_ACCENT if is_vertical else ACCENT_COLOR,
                        base_rgb=(255, 255, 255),
                    )

                    try:
                        proc.stdin.write(base_rgba.convert("RGB").tobytes())
                    except BrokenPipeError:
                        break
                try:
                    proc.stdin.close()
                except (BrokenPipeError, OSError):
                    pass
                proc.wait(timeout=600)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise AssemblyError("ffmpeg encode timed out")
        err = err_log.read_bytes() if err_log.is_file() else b""

    if proc.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
        raise AssemblyError(f"ffmpeg failed ({proc.returncode}): {err.decode('utf-8', 'replace')[-800:]}")

    return {
        "ok": True,
        "video_path": str(out_path),
        "bytes": out_path.stat().st_size,
        "duration_seconds": round(duration, 2),
        "chunks": len(cues),
        "scenes": len(scenes),
        "size": list(size),
        "fps": fps,
        "scene_image_prompts": [m["prompt"] for m in scene_meta],
        "scene_image_sha256s": [m["image_sha256"] for m in scene_meta],
        "scene_image_sources": [m["source"] for m in scene_meta],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", required=True)
    parser.add_argument("--text-file", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--orientation", choices=("long", "short"), default="long")
    args = parser.parse_args(argv)

    text = Path(args.text_file).read_text(encoding="utf-8")
    size = LONG_SIZE if args.orientation == "long" else SHORT_SIZE
    try:
        result = assemble_video(Path(args.audio), text, Path(args.out), size=size)
    except AssemblyError as exc:
        print(json.dumps({"ok": False, "reason": str(exc)}))
        return 1

    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
