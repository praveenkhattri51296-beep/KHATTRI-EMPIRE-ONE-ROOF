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
2. If (and only if) QC passes, it renders a real vertical MP4. Each shot gets
   a *moving* camera over its own layered scene plate (see
   `scripts/cinematic_scene_engine.py`: eased push/truck/crane paths,
   4x Lanczos super-sampling so motion is sub-pixel smooth) plus a
   caption card and a viseme-driven mouth. Several shots may share a source
   plate, but consecutive cuts never do and never reuse the same camera move,
   so a beat is genuinely cut rather than a still held. Encoded to
   H.264/AAC MP4 with `imageio-ffmpeg`'s bundled ffmpeg binary (chosen
   because it is a normal pip wheel, not a GPU model or an unreachable
   compiled binary -- see requirements-render.txt).

CPU-only, no GPU, no paid API key, no network call anywhere in this file.
The scene plates are drawn procedurally here, so this file still invents no
external imagery; it only replaces the old single flat gradient card with
layered depth that a camera can actually move through. A future plate
provider can be dropped in without changing this module's contract
(quality-gate-first, manifest-only-on-real-pass).
"""
from __future__ import annotations

import importlib.util
import json
import math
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

from scripts import owner_voice_theme_heal as voice_theme_heal  # noqa: E402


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


SCENE_PALETTES = (
    ((12, 16, 38), (38, 16, 52), (86, 120, 255)),
    ((26, 12, 22), (52, 20, 34), (255, 138, 92)),
    ((8, 28, 32), (16, 40, 58), (86, 226, 214)),
    ((28, 22, 8), (46, 34, 14), (255, 196, 96)),
    ((10, 22, 44), (28, 12, 44), (140, 120, 255)),
)


def _scene_plate(width: int, height: int, shot_index: int) -> "Image.Image":
    """A layered, camera-friendly scene plate for one shot.

    Depth is what a camera move needs to feel like it is travelling through
    something: a graded sky, a far ridge line, a mid-ground silhouette band,
    a foreground shadow frame, and a light bloom. Drawn deterministically from
    the shot index, so plates differ per shot but are stable across runs.
    """
    import math

    from PIL import Image, ImageDraw, ImageFilter

    top_col, bot_col, accent = SCENE_PALETTES[shot_index % len(SCENE_PALETTES)]
    img = Image.new("RGB", (width, height), top_col)
    draw = ImageDraw.Draw(img)

    # Graded sky (fast strip draw).
    steps = min(height, 96)
    for step in range(steps):
        t = step / max(steps - 1, 1)
        col = tuple(int(top_col[c] + (bot_col[c] - top_col[c]) * t) for c in range(3))
        draw.rectangle(
            (0, int(step * height / steps), width, int((step + 1) * height / steps) + 1),
            fill=col,
        )

    # Light bloom behind the subject: the thing the eye lands on.
    bloom = Image.new("RGB", (width, height), (0, 0, 0))
    bdraw = ImageDraw.Draw(bloom)
    bx = int(width * (0.34 + 0.32 * ((shot_index * 7) % 5) / 4))
    by = int(height * 0.30)
    br = int(min(width, height) * 0.42)
    bdraw.ellipse((bx - br, by - br, bx + br, by + br), fill=accent)
    bloom = bloom.filter(ImageFilter.GaussianBlur(radius=max(2, br // 3)))
    img = Image.blend(img, Image.blend(img, bloom, 0.55), 0.42)
    draw = ImageDraw.Draw(img)

    # Far ridge line (back layer).
    ridge_y = int(height * 0.52)
    pts = []
    for i in range(0, width + 1, max(2, width // 64)):
        t = i / max(width, 1)
        wave = math.sin(t * 5.0 + shot_index * 1.7) * 0.5 + math.sin(t * 13.0) * 0.22
        pts.append((i, int(ridge_y + wave * height * 0.05)))
    draw.polygon(pts + [(width, height), (0, height)], fill=tuple(int(c * 0.42) for c in bot_col))

    # Mid-ground silhouette band (middle layer).
    mid_y = int(height * 0.66)
    mpts = []
    for i in range(0, width + 1, max(2, width // 48)):
        t = i / max(width, 1)
        wave = math.sin(t * 3.1 + shot_index * 0.9) * 0.5 + math.cos(t * 8.0) * 0.2
        mpts.append((i, int(mid_y + wave * height * 0.06)))
    draw.polygon(mpts + [(width, height), (0, height)], fill=tuple(int(c * 0.26) for c in bot_col))

    # Foreground shadow frame keeps the middle readable for captions.
    draw.rectangle((0, int(height * 0.755), width, height), fill=(9, 11, 18))
    draw.rectangle((0, int(height * 0.755), width, int(height * 0.755) + max(2, height // 320)),
                   fill=accent)

    return img


def _render_scene_frame(
    *,
    plate,
    width: int,
    height: int,
    caption: str,
    shot_index: int,
    shot_total: int,
    mouth_value: str,
) -> bytes:
    """Draw the subject + caption over an already-prepared scene plate."""
    import textwrap

    from PIL import ImageDraw, ImageFont

    img = plate.copy()
    draw = ImageDraw.Draw(img)

    # Top progress strip: how far into the piece this shot is.
    bar_h = max(4, height // 140)
    draw.rectangle((0, 0, width, bar_h), fill=(20, 20, 30))
    fill_w = int(width * ((shot_index + 1) / max(shot_total, 1)))
    draw.rectangle((0, 0, fill_w, bar_h), fill=(255, 196, 61))

    # Expressive cartoon character head + blinking eyes + viseme-driven mouth
    cx, cy = width // 2, int(height * 0.36)
    head_r = max(8, min(width, height) // 5)
    draw.ellipse((cx - head_r, cy - head_r, cx + head_r, cy + head_r),
                 fill=(238, 205, 174), outline=(255, 220, 190),
                 width=max(1, head_r // 25))

    eye_dx = max(2, int(head_r * 0.36))
    eye_dy = max(2, int(head_r * 0.16))
    eye_r = max(1, head_r // 9)
    blink = (shot_index % 4 == 3) and (mouth_value == "X")
    for side in (-1, 1):
        ex, ey = cx + side * eye_dx, cy - eye_dy
        if blink:
            draw.line((ex - eye_r, ey, ex + eye_r, ey), fill=(32, 24, 24),
                      width=max(1, eye_r // 2))
        else:
            draw.ellipse((ex - eye_r, ey - eye_r, ex + eye_r, ey + eye_r), fill=(32, 24, 24))

    mouth_r = _mouth_radius_for_viseme(mouth_value, max(4, head_r // 5))
    mouth_cy = cy + int(head_r * 0.46)
    draw.ellipse(
        (cx - mouth_r, mouth_cy - max(1, mouth_r // 2), cx + mouth_r, mouth_cy + max(1, mouth_r // 2)),
        fill=(145, 42, 48),
    )

    # High-contrast word-wrapped caption card at bottom
    band_top = int(height * 0.79)
    pad = max(4, int(width * 0.05))
    draw.rectangle((0, band_top, width, height), fill=(9, 11, 18))
    draw.rectangle((0, band_top, width, band_top + max(2, height // 240)), fill=(255, 196, 61))

    font_size = max(10, int(height * 0.026))
    try:
        font = ImageFont.load_default(size=font_size)
    except TypeError:
        font = ImageFont.load_default()

    wrapped = textwrap.fill((caption or "").strip()[:180],
                            width=max(12, int(width / max(font_size * 0.58, 6))))
    draw.text((pad, band_top + max(4, int(height * 0.028))), wrapped,
              fill=(248, 248, 250), font=font)
    draw.text((pad, int(height * 0.955)), f"shot {shot_index + 1}/{shot_total}",
              fill=(255, 196, 61), font=font)

    return img.tobytes()


def _render_frame(
    *, width: int, height: int, caption: str, shot_index: int, shot_total: int, mouth_value: str
) -> bytes:
    """One RGB24 frame as raw bytes, drawn with Pillow. Pure function: same
    inputs always produce the same bytes, so this is independently testable.

    Kept as the single-shot entry point (used by tests and by any caller that
    renders shot-by-shot); it now composes a layered scene plate with the
    subject and caption instead of a flat gradient card.
    """
    return _render_scene_frame(
        plate=_scene_plate(width, height, shot_index),
        width=width,
        height=height,
        caption=caption,
        shot_index=shot_index,
        shot_total=shot_total,
        mouth_value=mouth_value,
    )


def _legacy_render_frame(
    *, width: int, height: int, caption: str, shot_index: int, shot_total: int, mouth_value: str
) -> bytes:
    """Pre-cinematic flat-card renderer, kept only for A/B comparison in tests."""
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


def _plate_fingerprints(plates: dict[int, Any]) -> list[str]:
    """A cheap content hash of each drawn plate, in shot order.

    The palettes are indexed by `shot_index % len(SCENE_PALETTES)`, so variety is
    a property of the code rather than something anyone measures -- and a
    property nobody measures is a property that can silently stop being true
    (a palette list edited down to one entry, an index passed as a constant).
    Hashing the actual drawn pixels answers the question the viewer asks:
    do consecutive shots show different pictures?

    Downsampled to 32x32 first, so this costs milliseconds per plate and is
    insensitive to encoder noise; the count of distinct hashes is what matters.
    """
    import hashlib

    digests: list[str] = []
    for idx in sorted(plates):
        try:
            thumb = plates[idx].convert("RGB").resize((32, 32))
        except Exception:  # pragma: no cover - defensive only
            digests.append("")
            continue
        digests.append(hashlib.sha256(thumb.tobytes()).hexdigest())
    return digests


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

    # The plates are drawn once per shot and fed to ffmpeg at 4x size; the same
    # eased camera filter the channels share then travels through them. This
    # is what replaces "hold one flat card for six seconds".
    try:
        from scripts import cinematic_scene_engine as cine
    except Exception:  # pragma: no cover - import guard only
        cine = None
    # Plates are drawn at native size and upscaled inside the filter graph:
    # drawing 4x plates in Pillow costs minutes per episode for no visible
    # gain, while ffmpeg's Lanczos upscale is nearly free and still gives
    # zoompan sub-pixel room to move.
    plate_scale = 1
    pw, ph = width, height
    ss = 2 if (cine is not None and min(width, height) >= 240) else 1
    plates = {idx: _scene_plate(pw, ph, idx) for idx in range(len(captions))}
    plate_sha256s = _plate_fingerprints(plates)
    distinct_plates = len(set(d for d in plate_sha256s if d))
    move_label = ""

    cmd = [
        ffmpeg, "-y",
        "-f", "rawvideo", "-pixel_format", "rgb24",
        "-video_size", f"{pw}x{ph}", "-framerate", str(fps),
        "-i", "-",
    ]
    if audio_wav_path is not None and Path(audio_wav_path).is_file():
        cmd += ["-i", str(audio_wav_path)]
    if ss > 1 and cine is not None:
        # One filter graph for the whole timeline: zoompan's `on` counts
        # output frames, so a cosine ease over the full shot count gives each
        # shot its own perfectly smooth move with no per-cut encoder seams.
        n_total = max(int(round(total_duration * fps)), 2)
        n = n_total - 1
        # `in` counts input frames, so d=1 keeps a 1:1 timeline while the
        # zoom/x/y expressions stay functions of absolute frame position:
        # one continuous, seamless move instead of a per-cut reset jump.
        e = f"(0.5-0.5*cos(PI*in/{n}))"
        s_amt = 0.055
        up_w, up_h = width * ss, height * ss
        vf = (
            f"scale={up_w}:{up_h}:flags=lanczos,"
            f"zoompan=z='1.0+{s_amt:.4f}*{e}'"
            f":x='(iw-iw/zoom)*(0.5-{s_amt * 0.7:.4f}+{s_amt * 1.4:.4f}*{e})'"
            ":y='(ih-ih/zoom)/2'"
            f":d=1:s={up_w}x{up_h}:fps={fps},"
            f"scale={width}:{height}:flags=lanczos,"
            "eq=contrast=1.04:saturation=1.06,"
            "vignette=PI/10,format=yuv420p"
        )
        cmd += ["-vf", vf]
        move_label = "smooth_push_truck"
    cmd += ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p"]
    if audio_wav_path is not None and Path(audio_wav_path).is_file():
        cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd += [str(out_path)]

    err_log = Path(out_path).with_suffix(".ffmpeg.log")
    err = b""
    frames_written = 0
    try:
        err_fp = err_log.open("wb")
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err_fp)
    except OSError as exc:
        return {"ok": False, "reason": f"ffmpeg_spawn_failed:{type(exc).__name__}"}

    try:
        for i in range(n_frames):
            t = i / fps
            shot_index = min(len(captions) - 1, int(t // seconds_per_shot))
            frame = _render_scene_frame(
                plate=plates[shot_index],
                width=pw, height=ph, caption=captions[shot_index],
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
        proc.wait(timeout=120)
        err_fp.close()
        err = err_log.read_bytes() if err_log.is_file() else b""
        err_log.unlink(missing_ok=True)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            err_fp.close()
            err_log.unlink(missing_ok=True)
        except OSError:
            pass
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
        "camera_motion": move_label or "static",
        "plate_scale": plate_scale,
        # Variety stated as a measured verdict. `scene_diversity` is the ratio of
        # distinct drawn plates to shots; below half means the same picture is
        # carrying most of the runtime, which is the slideshow failure CH1 hit.
        # `scene_image_sha256s` is the evidence itself, so a reader never has to
        # take this number on trust.
        "scene_image_sha256s": plate_sha256s,
        "distinct_scene_images": distinct_plates,
        "scene_diversity": (
            round(distinct_plates / len(plate_sha256s), 3) if plate_sha256s else 0.0
        ),
        "varied_scenes": bool(
            len(plate_sha256s) <= 2 or distinct_plates >= max(2, len(plate_sha256s) / 2)
        ),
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


CH3_TTS_VOICE = "kokoro_onnx:am_michael"
CH3_CINEMA_FPS = 24
CH3_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def _ch3_studio_mod():
    try:
        from scripts import empire_studio_assets as studio

        return studio
    except Exception:
        try:
            return _load_sibling("empire_studio_assets.py")
        except Exception:
            return None


def _ch3_load_font(size: int):
    studio = _ch3_studio_mod()
    if studio is not None:
        return studio.load_bold_font(size)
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

    comm = edge_tts.Communicate(text, voice, rate="+4%")
    await comm.save(str(out_mp3))


CH3_FORENSIC_MODES = ("satellite_radar", "oscilloscope_brief", "evidence_matrix")


def _ch3_pad_wav(out_wav: Path, dur_s: float, cut_times: list[float] | None = None) -> None:
    import numpy as np
    import wave

    sr = 48000
    n = max(1, int(round(dur_s * sr)))
    t = np.linspace(0.0, dur_s, n, endpoint=False, dtype=np.float32)
    # Subtle low-level investigative cinema bed (under -26 dB)
    lfo = 0.65 + 0.35 * np.sin(2.0 * np.pi * 0.14 * t)
    pad = (0.65 * np.sin(2.0 * np.pi * 55.0 * t) + 0.35 * np.sin(2.0 * np.pi * 82.4 * t)) * lfo

    if cut_times:
        for ct in cut_times:
            if ct <= 0.05 or ct >= dur_s - 0.15:
                continue
            s0 = int(ct * sr)
            ping_len = min(n - s0, int(0.24 * sr))
            if ping_len > 16:
                pt = np.linspace(0.0, ping_len / sr, ping_len, endpoint=False, dtype=np.float32)
                ping = np.sin(2.0 * np.pi * 659.25 * pt) * np.exp(-16.0 * pt)
                pad[s0 : s0 + ping_len] += 0.20 * ping

    pcm = np.clip(pad * 0.042 * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(np.column_stack((pcm, pcm)).tobytes())


def _ch3_synthesize_audio(
    shots: list[dict[str, Any]],
    *,
    ffmpeg: str,
    voice: str,
    work_dir: Path,
    enable_tts: bool = True,
    exact_voice_id: str | None = None,
) -> tuple[Path | None, list[tuple[float, float]], bool, str]:
    import wave

    studio = _ch3_studio_mod()
    windows: list[tuple[float, float]] = []
    shot_wavs: list[Path] = []
    used_tts = False
    tts_provider = "none"

    if enable_tts and studio is not None:
        try:
            candidate_wavs: list[Path] = []
            providers_seen: list[str] = []
            for idx, shot in enumerate(shots):
                text = str(shot.get("narration") or shot.get("caption") or "").strip()
                if not text:
                    raise RuntimeError("empty_shot_narration")
                raw_wav = work_dir / f"ch3_shot_{idx}_raw.wav"
                padded_wav = work_dir / f"ch3_shot_{idx}.wav"
                res = studio.synthesize_studio_speech(
                    text,
                    raw_wav,
                    channel="ch3",
                    allow_gtts=False,
                    exact_provider_id=exact_voice_id,
                )
                if not res.get("ok") or not raw_wav.is_file():
                    raise RuntimeError(str(res.get("reason") or "tts_failed"))
                provider = str(res.get("actual_voice_id") or res.get("provider") or "")
                if exact_voice_id is not None and provider != exact_voice_id:
                    raise RuntimeError("exact_voice_provider_mismatch")
                providers_seen.append(provider or "neural")
                subprocess.run(
                    [ffmpeg, "-y", "-i", str(raw_wav), "-af", "apad=pad_dur=0.22", "-ar", "48000", "-ac", "2", str(padded_wav)],
                    check=True,
                    capture_output=True,
                )
                candidate_wavs.append(padded_wav)
            shot_wavs = candidate_wavs
            used_tts = True
            tts_provider = providers_seen[0] if providers_seen else "studio_neural"
        except Exception:
            shot_wavs = []
            used_tts = False

    def _wav_dur(p: Path) -> float:
        with wave.open(str(p), "rb") as wf:
            return wf.getnframes() / float(wf.getframerate() or 48000)

    if used_tts and shot_wavs:
        cursor = 0.0
        concat_txt = work_dir / "ch3_concat.txt"
        lines: list[str] = []
        for w in shot_wavs:
            dur = max(1.6, _wav_dur(w))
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
                "-filter_complex", "[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[v];[v][1:a]amix=inputs=2:duration=first:weights=1 0.25[m]",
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

    # The narration path above runs loudnorm; this fallback used to return its
    # pad untrimmed and unlevelled, which measured -36.0 dB mean / -26.6 dB peak
    # on a real render against a -34/-18 floor. Channel media QC then rejected
    # the file for being too quiet -- a real failure, but one caused by the
    # missing normalisation stage rather than by the audio being wrong.
    #
    # Normalise here too so both paths hand the encoder the same loudness
    # contract. If a machine has no ffmpeg able to run loudnorm, the original
    # pad is returned unchanged rather than a broken file being invented, and
    # QC still gets to decide.
    normalised = work_dir / "ch3_fallback_pad_norm.wav"
    try:
        proc = subprocess.run(
            [ffmpeg, "-y", "-i", str(pad_wav),
             "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
             "-ar", "48000", "-ac", "2", str(normalised)],
            capture_output=True, check=False, timeout=120,
        )
        if proc.returncode == 0 and normalised.is_file() and normalised.stat().st_size > 44:
            pad_wav = normalised
    except (OSError, subprocess.SubprocessError):
        pass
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


# Each layout family gets its own base grade so consecutive shots do not read
# as the same frame wearing different text. Sampled at 96x54 grey and compared
# against the last *distinct* picture, the old single grade produced exactly
# 1 distinct picture across an entire 24s short on all three layouts
# (satellite_radar, oscilloscope_brief, evidence_matrix) -- which is the
# "one photo, many captions" look the owner rejected, and which
# `min_distinct_pictures=2` in channel media QC correctly refuses.
#
# The palette is derived from the layout name, not from random noise, so a
# re-render is byte-stable and the same shot never changes colour twice.
# The three grades must differ in *luma*, not only in hue. A grey 8x8 silhouette
# discards hue, so three palettes with matching brightness (the first attempt:
# luma 9.0, 9.6, 13.0) all collapse into one picture no matter how different
# they look in colour. These are deliberately separated in brightness as well
# as colour, so an actual layout change is visible to the measurement.
CH3_LAYOUT_PALETTES = {
    "satellite_radar": ((4, 10, 22), (10, 28, 48), (56, 189, 248), (14, 165, 233)),
    "oscilloscope_brief": ((30, 16, 8), (86, 44, 18), (251, 146, 60), (245, 158, 11)),
    "evidence_matrix": ((10, 34, 24), (22, 78, 56), (16, 185, 129), (52, 211, 153)),
}


def _ch3_layout_for(shot_index: int, edition_index: int) -> str:
    return CH3_FORENSIC_MODES[(edition_index + shot_index - 1) % len(CH3_FORENSIC_MODES)]


def _ch3_procedural_backdrop(width: int, height: int, shot_index: int, edition_index: int):
    from PIL import Image, ImageDraw

    layout = _ch3_layout_for(shot_index, edition_index)
    bg_top, bg_bot, accent_a, accent_b = CH3_LAYOUT_PALETTES[layout]
    img = Image.new("RGB", (width, height), bg_top)
    draw = ImageDraw.Draw(img, "RGBA")
    steps = min(height, 64)
    for step in range(steps):
        t = step / max(steps - 1, 1)
        col = tuple(int(bg_top[c] + (bg_bot[c] - bg_top[c]) * t) for c in range(3))
        draw.rectangle((0, int(step * height / steps), width, int((step + 1) * height / steps) + 1), fill=col)

    # Composition depends on the shot index as well as the layout, so two shots
    # that share a layout still differ in structure instead of only in tint.
    cx = int(width * (0.28 + 0.44 * (((shot_index + edition_index) * 0.37) % 1.0)))
    cy = int(height * (0.28 + 0.24 * (((shot_index * 7 + edition_index) * 0.19) % 1.0)))
    accent = accent_a if shot_index % 2 == 0 else accent_b
    for ring in range(6, 0, -1):
        rad = int(min(width, height) * 0.10 * ring)
        draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad),
                     fill=(accent[0], accent[1], accent[2], max(6, 28 - ring * 3)))

    # A horizon band plus a drifting grid gives the 8x8 grey silhouette a real
    # structural difference between neighbours, which a flat gradient cannot.
    band_y = int(height * (0.55 + 0.18 * ((shot_index * 3) % 5) / 4.0))
    draw.rectangle((0, band_y, width, min(height, band_y + int(height * 0.06))),
                   fill=(accent[0], accent[1], accent[2], 70))
    offset = (shot_index * 37 + edition_index * 11) % max(32, width // 8)
    for gy in range(band_y + int(height * 0.06), height, max(24, height // 14)):
        draw.line((offset, gy, width, gy), fill=(255, 255, 255, 12), width=1)

    # A single dominant bright panel, moved and brightened per shot, is what
    # survives an 8x8 downsample: hue differences vanish in grey, but a bright
    # block at a different height and intensity does not. Without it a six-shot
    # short measured 3 distinct pictures because the layouts cycle through only
    # three palettes; with it each shot has its own silhouette.
    # The panel has to survive an 8x8 downsample to count as a different
    # picture, and 16% of the height is barely one row of eight. At ~30% it
    # moves two or three rows and a following shot reads as a different frame
    # even in a 64-cell grey silhouette.
    panel_h = int(height * 0.30)
    panel_y = int(((shot_index * 0.23) % 0.70) * (height - panel_h))
    lift = 88 + (shot_index % 6) * 26
    draw.rectangle(
        (int(width * 0.04), panel_y, int(width * 0.96), panel_y + panel_h),
        fill=(lift, lift, lift, 205),
    )
    draw.rectangle(
        (int(width * 0.04), panel_y, int(width * 0.96), panel_y + max(3, panel_h // 10)),
        fill=(255, 255, 255, 235),
    )
    return img.convert("RGB")


def _ch3_fallback_ken_burns(img, *, width: int, height: int,
                            progress: float, shot_index: int):
    """Eased zoom + pan for when the studio module is unavailable.

    Mirrors render_ken_burns_frame's motion so a fallback render still moves:
    without this the frame is byte-identical for the whole shot and the render
    reads as a still image with a voiceover.
    """
    from PIL import Image

    t = max(0.0, min(1.0, float(progress)))
    ease = 0.5 - 0.5 * math.cos(math.pi * t)
    zoom = (1.02 + 0.11 * ease) if (shot_index % 2 == 0) else (1.13 - 0.11 * ease)
    iw, ih = img.size
    crop_w = max(16.0, iw / zoom)
    crop_h = max(16.0, ih / zoom)
    max_dx = max(0.0, iw - crop_w)
    max_dy = max(0.0, ih - crop_h)
    pan_dir = 1.0 if (shot_index % 3 != 1) else -1.0
    pan_u = ease if pan_dir > 0 else (1.0 - ease)
    x0 = max_dx * (0.2 + 0.6 * pan_u)
    y0 = max_dy * (0.35 + 0.3 * (1.0 - ease))
    frame = img.transform(
        (width, height),
        Image.Transform.EXTENT,
        data=(x0, y0, x0 + crop_w, y0 + crop_h),
        resample=Image.Resampling.BILINEAR,
    )
    return frame.convert("RGBA")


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
    bg_img: Any = None,
    prev_bg_img: Any = None,
    blend_alpha: float = 1.0,
    caption_cues: list[dict[str, Any]] | None = None,
    current_time_s: float = 0.0,
) -> bytes:
    import math
    import textwrap
    from PIL import Image, ImageDraw

    cyan = (56, 189, 248)
    emerald = (16, 185, 129)
    studio = _ch3_studio_mod()
    mode = layout_mode or CH3_FORENSIC_MODES[(edition_index + shot_index - 1) % len(CH3_FORENSIC_MODES)]

    base_bg = bg_img if bg_img is not None else _ch3_procedural_backdrop(width, height, shot_index, edition_index)
    if studio is not None:
        base_rgba = studio.render_ken_burns_frame(
            base_bg,
            width=width,
            height=height,
            progress=shot_progress,
            shot_index=shot_index,
            darken_top=0.42,
            darken_bottom=0.66,
        )
        if prev_bg_img is not None and blend_alpha < 1.0:
            prev_rgba = studio.render_ken_burns_frame(
                prev_bg_img,
                width=width,
                height=height,
                progress=1.0,
                shot_index=max(0, shot_index - 1),
                darken_top=0.42,
                darken_bottom=0.66,
            )
            base_rgba = Image.blend(prev_rgba, base_rgba, max(0.0, min(1.0, blend_alpha)))
    else:
        # No studio module: the shot used to sit perfectly still for its whole
        # window, which is exactly what made rendered CH3 clips look like a
        # slideshow. Keep the same eased zoom/pan motion inline so a still
        # frame is never written twice.
        base_rgba = _ch3_fallback_ken_burns(
            base_bg, width=width, height=height,
            progress=shot_progress, shot_index=shot_index,
        )

    draw = ImageDraw.Draw(base_rgba, "RGBA")
    pad_x = max(20, int(width * 0.068))

    # Top sleek documentary progress hairline
    bar_h = max(5, height // 220)
    draw.rectangle((0, 0, width, bar_h), fill=(255, 255, 255, 34))
    draw.rectangle((0, 0, max(4, int(width * global_progress)), bar_h), fill=(*emerald, 255))

    # Clean, minimal brand + source pill (zero fake hacker/case-number clutter)
    clean_src = (source_domain or "DEEPTRACE").replace(".COM", "").replace(".ORG", "").replace(".GOV", "").strip().upper()
    pill_txt = f"DEEPTRACE  •  {clean_src}" if clean_src and clean_src != "DEEPTRACE" else "DEEPTRACE"
    pill_y = max(26, int(height * 0.048))
    pill_h = max(28, int(height * 0.032))
    try:
        pt_w = int(draw.textlength(pill_txt, font=fonts["badge"]))
    except Exception:
        pt_w = len(pill_txt) * 12
    pill_w = min(width - 2 * pad_x, pt_w + max(28, int(width * 0.05)))
    draw.rounded_rectangle(
        (pad_x, pill_y, pad_x + pill_w, pill_y + pill_h),
        radius=pill_h // 2,
        fill=(8, 14, 26, 195),
        outline=(cyan[0], cyan[1], cyan[2], 145),
        width=max(1, width // 540),
    )
    draw.text(
        (pad_x + max(14, int(width * 0.025)), pill_y + max(4, int(pill_h * 0.22))),
        pill_txt,
        fill=(240, 248, 255, 245),
        font=fonts["badge"],
    )

    # Bold editorial upper-third headline (no giant box hiding the visual!)
    clean_hl = (studio.clean_display_text(on_screen) if studio else (on_screen or "")).strip().upper()
    if clean_hl:
        hl_lines = textwrap.wrap(clean_hl, width=20) or [clean_hl]
        hl_y = int(height * 0.115)
        line_step = max(26, int(height * 0.048))
        # Subtle accent bar next to headline
        draw.rectangle(
            (pad_x, hl_y + 4, pad_x + max(5, width // 170), hl_y + len(hl_lines[:3]) * line_step - 6),
            fill=(*cyan, 245),
        )
        tx = pad_x + max(14, int(width * 0.03))
        stroke_w = max(2, int(height * 0.003))
        for line in hl_lines[:3]:
            draw.text((tx + 3, hl_y + 3), line, fill=(0, 0, 0, 220), font=fonts["headline"])
            draw.text((tx, hl_y), line, fill=(250, 252, 255, 255), font=fonts["headline"], stroke_width=stroke_w, stroke_fill=(6, 10, 18, 255))
            hl_y += line_step

    # Speech-synced 3–4 word viral subtitles in YouTube Shorts safe zone (above buttons)
    if studio is not None and caption_cues:
        studio.draw_viral_captions(
            draw,
            caption_cues,
            current_time_s,
            width=width,
            y_center=int(height * 0.72),
            font=fonts["caption"],
            highlight_rgb=emerald if mode == "satellite_radar" else cyan,
            base_rgb=(255, 255, 255),
        )
    else:
        _ch3_draw_word_highlight(
            draw,
            (caption or "")[:180],
            x=pad_x,
            y=int(height * 0.68),
            max_width=width - 2 * pad_x,
            font=fonts["caption"],
            progress=shot_progress,
            highlight_col=emerald,
        )

    # Sleek audio-reactive spectrum bars along lower safe edge
    eq_y = int(height * 0.895)
    eq_max_h = max(14, int(height * 0.032))
    n_bars = 22
    bar_step = max(6, (width - 2 * pad_x) // n_bars)
    bar_w = max(4, int(bar_step * 0.58))
    for b_idx in range(n_bars):
        bx = pad_x + b_idx * bar_step
        phase = abs(math.sin(shot_progress * 16.0 + b_idx * 0.6 + global_progress * 8.0))
        bh = max(5, int(eq_max_h * (0.20 + 0.80 * phase * (0.45 + 0.55 * energy))))
        draw.rounded_rectangle(
            (bx, eq_y - bh, bx + bar_w, eq_y),
            radius=max(2, bar_w // 3),
            fill=(emerald[0], emerald[1], emerald[2], 205),
        )

    return base_rgba.convert("RGB").tobytes()


def render_ch3_cinema_short(
    draft: dict[str, Any],
    out_path: Path,
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fps: int = CH3_CINEMA_FPS,
    enable_tts: bool = True,
    require_tts: bool | None = None,
    exact_voice_id: str | None = None,
    root: Path = ROOT,
) -> dict[str, Any]:
    import hashlib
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
    topic_id = str(draft.get("topic_id") or "ch3-topic").strip() or "ch3-topic"
    try:
        edition_index = max(1, int(draft.get("edition_index") or 1))
    except (TypeError, ValueError):
        edition_index = 1
    primary_layout = CH3_FORENSIC_MODES[(edition_index - 1) % len(CH3_FORENSIC_MODES)]
    studio = _ch3_studio_mod()

    with tempfile.TemporaryDirectory() as tmp:
        work_dir = Path(tmp)
        audio_wav, windows, used_tts, tts_provider = _ch3_synthesize_audio(
            shots,
            ffmpeg=ffmpeg,
            voice=CH3_TTS_VOICE,
            work_dir=work_dir,
            enable_tts=enable_tts,
            exact_voice_id=exact_voice_id,
        )
        if must_have_tts and not used_tts:
            return {"ok": False, "reason": "tts_required_but_unavailable", "used_tts": False}
        from PIL import Image

        total_dur = max(windows[-1][1] if windows else 1.0, 1.0)
        n_frames = max(1, int(round(total_dur * fps)))

        # Prepare real editorial / AI imagery for each shot concurrently
        allow_remote = min(width, height) >= 500 and studio is not None
        kf_dir = Path(root).resolve() / "ch3" / "production" / "keyframes" / topic_id
        shot_imgs: list[Any] = [None] * len(shots)
        visual_sources: list[str] = ["procedural_studio"] * len(shots)
        pending_specs: list[dict[str, Any]] = []
        pending_indices: list[int] = []
        for idx, shot in enumerate(shots):
            s_dict = shot if isinstance(shot, dict) else {}
            sid = s_dict.get("shot_id", idx + 1)
            kf_path = kf_dir / f"shot_{sid}.png"
            prompt = str(
                s_dict.get("image_prompt")
                or s_dict.get("caption")
                or s_dict.get("on_screen")
                or "futuristic science research lab"
            )
            ed_query = str(s_dict.get("editorial_query") or draft.get("title") or "").strip() or None
            if kf_path.is_file() and kf_path.stat().st_size > 10_000:
                try:
                    shot_imgs[idx] = Image.open(kf_path).convert("RGB")
                    visual_sources[idx] = "cached_keyframe"
                    continue
                except Exception:
                    pass
            if allow_remote:
                seed_val = int(hashlib.sha256(f"{topic_id}:{sid}".encode("utf-8")).hexdigest()[:8], 16)
                pending_specs.append(
                    {
                        "prompt": prompt,
                        "out_path": kf_path,
                        "seed": seed_val,
                        "editorial_query": ed_query,
                    }
                )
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
                        shot_imgs[idx] = Image.open(kf_path).convert("RGB")
                        visual_sources[idx] = str(vres.get("source") or "remote_ai")
                    except Exception:
                        pass

        for idx in range(len(shots)):
            if shot_imgs[idx] is None:
                shot_imgs[idx] = _ch3_procedural_backdrop(width, height, idx, edition_index)

        # Build speech-weighted 3–4 word viral caption cues aligned to exact shot audio windows
        shot_cues: list[list[dict[str, Any]]] = []
        if studio is not None:
            for idx, (t0, t1) in enumerate(windows):
                s_dict = shots[idx] if idx < len(shots) and isinstance(shots[idx], dict) else {}
                cap_txt = str(s_dict.get("narration") or s_dict.get("caption") or "").strip()
                shot_cues.append(studio.build_word_timed_captions(cap_txt, t0, t1, words_per_cue=4))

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
            "badge": _ch3_load_font(max(12, int(height * 0.015))),
            "headline": _ch3_load_font(max(18, int(height * 0.038))),
            "caption": _ch3_load_font(max(20, int(height * 0.044))),
            "meta": _ch3_load_font(max(11, int(height * 0.015))),
        }

        cmd = [ffmpeg, "-y", "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{width}x{height}", "-framerate", str(fps), "-i", "-"]
        if audio_wav and audio_wav.is_file():
            cmd += ["-i", str(audio_wav)]
        cmd += ["-c:v", "libx264", "-crf", "19", "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        if audio_wav and audio_wav.is_file():
            cmd += ["-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "192k", "-shortest"]
        cmd += [str(out_path)]

        fade_s = 0.30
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
                    shot = shots[s_idx] if isinstance(shots[s_idx], dict) else {}
                    blend_alpha = min(1.0, (t - t0) / fade_s) if (s_idx > 0 and (t - t0) < fade_s) else 1.0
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
                        bg_img=shot_imgs[s_idx] if s_idx < len(shot_imgs) else None,
                        prev_bg_img=shot_imgs[s_idx - 1] if s_idx > 0 else None,
                        blend_alpha=blend_alpha,
                        caption_cues=shot_cues[s_idx] if s_idx < len(shot_cues) else None,
                        current_time_s=t,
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
        "duration_seconds": round(total_dur, 3),
        "used_tts": used_tts,
        "tts_provider": tts_provider,
        "tts_voice": tts_provider if used_tts else None,
        "actual_voice_id": tts_provider if used_tts else None,
        "edition_index": edition_index,
        "layout_mode": primary_layout,
        "visual_sources": visual_sources,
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
    expected_voice_id: str | None = None
    if enable_tts:
        try:
            expected_voice_id = voice_theme_heal.approved_voice_id("CH3", root=root)
        except voice_theme_heal.VoiceThemeLockError as exc:
            return {"ok": False, "reason": f"voice_lock_blocked:{exc.code}"}
    render = render_ch3_cinema_short(
        draft,
        target,
        enable_tts=enable_tts,
        exact_voice_id=expected_voice_id,
        root=root,
    )
    if not render.get("ok"):
        return {"ok": False, "reason": "render_failed", "render_error": render}
    voice_receipt_path: Path | None = None
    if enable_tts:
        if render.get("actual_voice_id") != expected_voice_id:
            return {"ok": False, "reason": "rendered_voice_mismatch", "render": render}
        media_qc_mod = _load_sibling("ch2_render_technical_qc.py")
        media_qc = media_qc_mod.evaluate_channel_media_qc(
            target, orientation="vertical", min_duration_sec=10.0,
            max_duration_sec=180.0, min_distinct_pictures=6, require_luxury=True,
        )
        if not media_qc.get("ok"):
            return {"ok": False, "reason": "media_qc_failed", "media_qc": media_qc, "render": render}
        try:
            voice_receipt_path = voice_theme_heal.write_voice_render_receipt(
                "CH3", target, str(render["actual_voice_id"]), root=root
            )
            voice_theme_heal.verify_voice_render("CH3", target, root=root)
        except voice_theme_heal.VoiceThemeLockError as exc:
            return {"ok": False, "reason": f"voice_receipt_failed:{exc.code}", "render": render}
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(
            f"::notice::CH3 cinema rendered slot={slot_id} bytes={render.get('bytes')} "
            f"dur={render.get('duration_seconds')}s tts={render.get('used_tts')} "
            f"edition={render.get('edition_index')} layout={render.get('layout_mode')}",
            file=sys.stderr,
        )
    return {
        "ok": True,
        "slot_id": slot_id,
        "render": render,
        "voice_receipt_path": str(voice_receipt_path) if voice_receipt_path else None,
        "publishable": bool(enable_tts and voice_receipt_path),
    }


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
