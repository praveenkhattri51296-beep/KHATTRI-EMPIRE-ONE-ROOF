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
    from PIL import Image, ImageDraw

    # Deterministic per-shot background color so shots are visibly distinct
    # in a render without needing any external art assets.
    palette = [
        (30, 30, 60), (60, 30, 30), (30, 60, 30), (60, 60, 30),
        (30, 60, 60), (60, 30, 60), (45, 45, 45), (20, 50, 70),
    ]
    bg = palette[shot_index % len(palette)]
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)

    # Simple face: head circle + mouth circle whose size reacts to the
    # viseme value, so the render visibly lip-syncs even without real art.
    cx, cy = width // 2, int(height * 0.38)
    head_r = min(width, height) // 6
    draw.ellipse((cx - head_r, cy - head_r, cx + head_r, cy + head_r), fill=(230, 200, 170))
    mouth_r = _mouth_radius_for_viseme(mouth_value, max(6, head_r // 6))
    mouth_cy = cy + int(head_r * 0.5)
    draw.ellipse(
        (cx - mouth_r, mouth_cy - mouth_r // 2, cx + mouth_r, mouth_cy + mouth_r // 2),
        fill=(120, 40, 40),
    )

    # Caption band + shot counter, matching CH3's "on-screen text" style
    # decision in config/ch3-content-direction.json.
    band_top = int(height * 0.72)
    draw.rectangle((0, band_top, width, height), fill=(0, 0, 0))
    text = (caption or "").strip()[:140]
    draw.text((width * 0.06, band_top + height * 0.04), text, fill=(255, 255, 255))
    draw.text((width * 0.06, height * 0.95), f"shot {shot_index + 1}/{shot_total}", fill=(180, 180, 180))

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
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    if audio_wav_path is not None and Path(audio_wav_path).is_file():
        cmd += ["-c:a", "aac", "-shortest"]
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


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        draft_path = ROOT / "ch3" / "production" / "drafts" / "CH3-DRAFT-001.json"
    else:
        draft_path = Path(argv[0])
    audio = Path(argv[1]) if len(argv) > 1 else None
    result = produce_first_asset(draft_path, audio_wav_path=audio)
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
