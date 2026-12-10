#!/usr/bin/env python3
"""Shared cinematic scene layer -- real camera motion over real stills.

The problem this solves: CH3's render engine drew a single flat gradient card
per shot and held it. That reads as a slideshow no matter how good the audio
is, which is exactly the "ghatiya" the owner rejected. Repeating the same
still 8 times does not fix it either.

This module is the reusable middle layer the channels already needed:

  * ``CameraMove`` -- a deterministic, seamless camera path (push in, pull
    out, truck left/right, crane up/down) expressed as an ffmpeg filter. Motion
    is eased with a cosine so there is no visible start/stop jolt and no
    zoompan integer-step jitter (the frame is super-sampled 4x with Lanczos
    before the crop, so sub-pixel movement is real movement).
  * ``build_scene_clip`` -- one still -> one moving clip, with light grading and
    an optional vertical-ish aspect so the same engine serves CH2/CH3/FB.
  * ``cut_plan`` -- turns N stills into a multi-cut timeline where a long beat
    is broken into several *different* shots (different image, different
    move, different framing) instead of one frozen frame. This is what makes a
    7-8 minute episode feel cut rather than stretched.

Nothing here invents imagery: it only drives motion and timing over images
that already exist, so it stays inside the "build nothing new" rule.
"""
from __future__ import annotations

import math
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[1]

# A shot shorter than this reads as a flash frame; longer than this reads as a
# frozen slide. The engine refuses to emit either without being told to.
MIN_CUT_SECONDS = 1.2
MAX_COMFORT_CUT_SECONDS = 8.0


def ffmpeg_exe() -> str | None:
    """Locate ffmpeg without requiring a system install (imageio fallback)."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
    except Exception:
        return None
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


@dataclass(frozen=True)
class CameraMove:
    """One eased camera path. ``kind`` names the motion, ``strength`` its size."""

    kind: str = "push_in"
    strength: float = 0.06

    @property
    def known(self) -> bool:
        return self.kind in {
            "push_in", "pull_out", "truck_right", "truck_left",
            "crane_up", "crane_down", "drift",
        }


# Cycling order chosen so two consecutive cuts never share a move type, which
# is what keeps a long beat from looking like one continuous zoom.
MOVE_CYCLE: tuple[CameraMove, ...] = (
    CameraMove("push_in", 0.07),
    CameraMove("truck_right", 0.05),
    CameraMove("pull_out", 0.05),
    CameraMove("crane_up", 0.04),
    CameraMove("truck_left", 0.05),
    CameraMove("drift", 0.03),
    CameraMove("crane_down", 0.04),
)


def move_for(index: int) -> CameraMove:
    """Deterministic move for cut ``index`` (stable across runs)."""
    return MOVE_CYCLE[index % len(MOVE_CYCLE)]


def _ease(frames: int) -> str:
    n = max(frames - 1, 1)
    return f"(0.5-0.5*cos(PI*on/{n}))"


def camera_filter(
    move: CameraMove,
    *,
    frames: int,
    width: int,
    height: int,
    fps: int = 30,
    supersample: int = 4,
) -> str:
    """Build the ffmpeg video filter for one moving shot.

    Order matters: upscale first so the crop window can land on sub-pixel
    positions, then zoompan at the supersampled size, then scale back down.
    Doing zoompan at final size is what produces the classic stepping/jitter.
    """
    if frames < 2:
        raise ValueError("need at least 2 frames for motion")
    if not move.known:
        raise ValueError(f"unknown camera move: {move.kind}")
    ss = max(1, int(supersample))
    up_w, up_h = width * ss, height * ss
    e = _ease(frames)
    s = max(0.0, min(0.35, float(move.strength)))

    # zoompan works in the supersampled space; x/y are the top-left of the
    # window, so every expression centres by default and offsets from there.
    centre_x = "iw/2-(iw/zoom/2)"
    centre_y = "ih/2-(ih/zoom/2)"
    if move.kind == "push_in":
        z = f"1.0+{s:.4f}*{e}"
        x, y = centre_x, centre_y
    elif move.kind == "pull_out":
        z = f"{1.0 + s:.4f}-{s:.4f}*{e}"
        x, y = centre_x, centre_y
    elif move.kind == "truck_right":
        z = f"{1.0 + s:.4f}"
        x = f"(iw-iw/zoom)*(0.5-{s:.4f}+{2 * s:.4f}*{e})"
        y = centre_y
    elif move.kind == "truck_left":
        z = f"{1.0 + s:.4f}"
        x = f"(iw-iw/zoom)*(0.5+{s:.4f}-{2 * s:.4f}*{e})"
        y = centre_y
    elif move.kind == "crane_up":
        z = f"{1.0 + s:.4f}"
        x = centre_x
        y = f"(ih-ih/zoom)*(0.5+{s:.4f}-{2 * s:.4f}*{e})"
    elif move.kind == "crane_down":
        z = f"{1.0 + s:.4f}"
        x = centre_x
        y = f"(ih-ih/zoom)*(0.5-{s:.4f}+{2 * s:.4f}*{e})"
    else:  # drift -- a very slow combined push + sideways creep
        z = f"1.0+{s * 0.6:.4f}*{e}"
        x = f"(iw-iw/zoom)*(0.5-{s * 0.3:.4f}+{s * 0.6:.4f}*{e})"
        y = centre_y

    return ",".join(
        [
            f"scale={up_w}:{up_h}:flags=lanczos:force_original_aspect_ratio=increase",
            f"crop={up_w}:{up_h}",
            f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={up_w}x{up_h}:fps={fps}",
            f"scale={width}:{height}:flags=lanczos",
            "eq=contrast=1.05:saturation=1.08:gamma=0.99",
            "vignette=PI/9",
            "format=yuv420p",
        ]
    )


def build_scene_clip(
    image: Path,
    out_path: Path,
    *,
    seconds: float,
    move: CameraMove | None = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    audio: Path | None = None,
    crf: int = 19,
    preset: str = "veryfast",
) -> dict[str, Any]:
    """Render one still into one moving clip. Returns an honest result dict."""
    ffmpeg = ffmpeg_exe()
    if not ffmpeg:
        return {"ok": False, "reason": "ffmpeg_unavailable"}
    image = Path(image)
    out_path = Path(out_path)
    if not image.is_file() or image.stat().st_size == 0:
        return {"ok": False, "reason": f"image_missing:{image}"}
    if seconds <= 0:
        return {"ok": False, "reason": "non_positive_duration"}

    move = move or CameraMove()
    frames = max(2, int(round(seconds * fps)))
    vf = camera_filter(move, frames=frames, width=width, height=height, fps=fps)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    has_audio_input = audio is not None and Path(audio).is_file()
    # Every input must be declared before any output option, so the silent
    # fallback track is added here rather than after -vf.
    cmd = [ffmpeg, "-y", "-loop", "1", "-i", str(image)]
    cmd += ["-i", str(audio)] if has_audio_input else [
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"
    ]
    cmd += ["-vf", vf, "-t", f"{seconds:.3f}", "-map", "0:v:0", "-map", "1:a:0"]
    cmd += ["-c:v", "libx264", "-crf", str(crf), "-preset", preset, "-pix_fmt", "yuv420p"]
    if has_audio_input:
        cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "2",
                "-c:a", "aac", "-b:a", "192k", "-shortest"]
    else:
        # A silent-but-present audio track keeps platform players from
        # stalling and keeps technical QC honest about there being audio.
        cmd += ["-c:a", "aac", "-b:a", "128k", "-shortest"]
    cmd += [str(out_path)]

    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
        return {
            "ok": False,
            "reason": "ffmpeg_encode_failed",
            "stderr_tail": (done.stderr or "")[-600:],
            "command": cmd,
        }
    return {
        "ok": True,
        "clip_path": str(out_path),
        "bytes": out_path.stat().st_size,
        "seconds": round(seconds, 3),
        "frames": frames,
        "move": move.kind,
    }


@dataclass(frozen=True)
class Cut:
    image: Path
    seconds: float
    move: CameraMove
    label: str = ""


def cut_plan(
    images: Sequence[Path],
    *,
    total_seconds: float,
    target_cut_seconds: float = 3.2,
    max_cut_seconds: float = MAX_COMFORT_CUT_SECONDS,
    beats: Iterable[str] | None = None,
) -> list[Cut]:
    """Break ``total_seconds`` into real cuts over the available stills.

    A beat that nominally runs 20s becomes ~6 cuts of ~3.3s each. Images cycle,
    but never the same image twice in a row, and each cut gets a different
    camera move, so a reused still is re-framed rather than repeated. Cuts are
    spread evenly (no orphan last cut longer than ``max_cut_seconds``).
    """
    images = [Path(p) for p in images]
    if not images:
        raise ValueError("cut_plan needs at least one image")
    if total_seconds <= 0:
        raise ValueError("total_seconds must be positive")

    count = max(1, int(math.ceil(total_seconds / max(target_cut_seconds, MIN_CUT_SECONDS))))
    # Keep every cut inside the comfort window.
    while count > 1 and total_seconds / count > max_cut_seconds:
        count += 1
    count = max(count, len(images))  # every still gets at least one cut
    per = total_seconds / count

    labels = list(beats or [])
    cuts: list[Cut] = []
    last_img = -1
    for i in range(count):
        idx = i % len(images)
        if idx == last_img and len(images) > 1:
            idx = (idx + 1) % len(images)
        last_img = idx
        cuts.append(
            Cut(
                image=images[idx],
                seconds=round(per, 4),
                move=move_for(i),
                label=(labels[i % len(labels)] if labels else ""),
            )
        )
    return cuts


def concat_clips(clips: Sequence[Path], out_path: Path) -> dict[str, Any]:
    """Stream-copy concatenate already-encoded clips into one file."""
    ffmpeg = ffmpeg_exe()
    if not ffmpeg:
        return {"ok": False, "reason": "ffmpeg_unavailable"}
    clips = [Path(c) for c in clips]
    if not clips:
        return {"ok": False, "reason": "no_clips"}
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    listing = out_path.with_suffix(".concat.txt")
    listing.write_text("".join(f"file '{c.as_posix()}'\n" for c in clips), encoding="utf-8")
    done = subprocess.run(
        [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(out_path)],
        capture_output=True,
        text=True,
    )
    listing.unlink(missing_ok=True)
    if done.returncode != 0 or not out_path.is_file():
        return {"ok": False, "reason": "concat_failed", "stderr_tail": (done.stderr or "")[-600:]}
    return {"ok": True, "video_path": str(out_path), "bytes": out_path.stat().st_size, "clips": len(clips)}
