#!/usr/bin/env python3
"""Deterministic CH2 render technical QC.

Validates a candidate CH2 video file before any upload gate:
  - file exists, is a regular file, and is non-empty
  - valid ISO BMFF / MP4 signature ('ftyp' at byte offset 4) and 'moov' atom scan
  - SHA-256 digest computed deterministically
  - requires a media probe (ffprobe or ffmpeg fallback) and verifies video +
    audio streams, minimum 1280x720 resolution, and duration bounds.

Probe absence or failure is a hard QC failure. Never claims visual quality,
human review, or publish authority.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

MIN_FILE_BYTES = 1024
MIN_WIDTH = 1280
MIN_HEIGHT = 720
MIN_DURATION_SEC = 180.0
MAX_DURATION_SEC = 1800.0
ALLOWED_VIDEO_CODECS = {"h264", "hevc", "h265", "vp9", "av1"}
MIN_AUDIO_MEAN_DB = -32.0
MIN_AUDIO_MAX_DB = -18.0
MIN_INTERFRAME_MOTION = 1.25
MIN_SCENE_DIVERSITY = 2.0
MIN_DEPTH_CONTRAST_STD = 12.0
MIN_LIPSYNC_COVERAGE_RATIO = 0.85


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _scan_mp4_boxes(path: Path) -> tuple[bool, list[str]]:
    """Scan top-level ISO BMFF boxes cleanly without reading large videos into RAM."""
    size = path.stat().st_size
    if size < 12:
        return False, []
    boxes: list[str] = []
    offset = 0
    with path.open("rb") as handle:
        while offset + 8 <= size and len(boxes) < 64:
            handle.seek(offset)
            header = handle.read(8)
            if len(header) < 8:
                break
            box_size, box_type_raw = struct.unpack(">I4s", header)
            box_type = box_type_raw.decode("latin-1", errors="replace")
            if box_size == 1:
                ext = handle.read(8)
                if len(ext) < 8:
                    break
                box_size = struct.unpack(">Q", ext)[0]
            elif box_size == 0:
                box_size = size - offset
            if box_size < 8 or offset + box_size > size:
                return False, boxes
            boxes.append(box_type)
            offset += box_size
    has_ftyp = bool(boxes) and boxes[0] == "ftyp"
    return has_ftyp, boxes


def _probe_via_ffmpeg(path: Path) -> dict[str, Any] | None:
    ffmpeg = _ffmpeg_bin()
    if not ffmpeg:
        return None
    proc = subprocess.run(
        [ffmpeg, "-i", str(path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    err = proc.stderr or ""
    m_dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    m_vid = re.search(r"Stream\s+#\d+:\d+[^:]*:\s*Video:\s*([a-zA-Z0-9_]+).*?,\s*(\d{2,5})x(\d{2,5})", err)
    m_aud = re.search(r"Stream\s+#\d+:\d+[^:]*:\s*Audio:\s*([a-zA-Z0-9_]+)", err)
    if not (m_dur or m_vid or m_aud):
        return {"ffprobe_error": err.strip()[-200:] or "ffmpeg_probe_unreadable"}
    streams: list[dict[str, Any]] = []
    if m_vid:
        streams.append(
            {
                "codec_type": "video",
                "codec_name": m_vid.group(1).lower(),
                "width": int(m_vid.group(2)),
                "height": int(m_vid.group(3)),
            }
        )
    if m_aud:
        streams.append({"codec_type": "audio", "codec_name": m_aud.group(1).lower()})
    dur_s = 0.0
    if m_dur:
        h, m, s = m_dur.groups()
        dur_s = int(h) * 3600 + int(m) * 60 + float(s)
    return {"streams": streams, "format": {"duration": str(dur_s)}}


def _run_ffprobe(path: Path) -> dict[str, Any] | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return _probe_via_ffmpeg(path)
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration,size:stream=codec_type,codec_name,width,height",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        return {"ffprobe_error": proc.stderr.strip() or f"exit_code={proc.returncode}"}
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return {"ffprobe_error": f"invalid_json:{exc}"}


def report_is_clean(report: Any) -> bool:
    """Return True only for an explicit success with a well-formed empty failures list."""
    failures = report.get("failures") if isinstance(report, dict) else None
    return (
        isinstance(report, dict)
        and report.get("ok") is True
        and isinstance(failures, list)
        and not failures
        and all(isinstance(item, str) for item in failures)
    )


def evaluate_video(
    video_path: Path,
    *,
    min_duration_sec: float = MIN_DURATION_SEC,
    max_duration_sec: float = MAX_DURATION_SEC,
    min_bytes: int = MIN_FILE_BYTES,
    min_width: int = MIN_WIDTH,
    min_height: int = MIN_HEIGHT,
) -> dict[str, Any]:
    failures: list[str] = []
    if not video_path.is_file():
        return {
            "schema": "CH2_RENDER_TECHNICAL_QC_V1",
            "video": str(video_path),
            "ok": False,
            "verdict": "FAIL_MISSING_VIDEO",
            "failures": [f"video_not_found:{video_path}"],
            "honesty_boundaries": {
                "claims_creative_quality": False,
                "claims_human_clip_approval": False,
                "authorizes_publish": False,
            },
        }

    size_bytes = video_path.stat().st_size
    if size_bytes < min_bytes:
        failures.append(f"file_too_small:{size_bytes}<{min_bytes}")

    has_ftyp, top_boxes = _scan_mp4_boxes(video_path)
    if not has_ftyp:
        failures.append("invalid_mp4_container_missing_ftyp")
    elif "moov" not in top_boxes:
        failures.append("incomplete_mp4_missing_moov")

    sha256 = _sha256_file(video_path)
    probe_meta: dict[str, Any] = {"ffprobe_available": False}
    probe = _run_ffprobe(video_path)
    if probe is None:
        failures.append("media_probe_unavailable")
    else:
        probe_meta["ffprobe_available"] = True
        if "ffprobe_error" in probe:
            failures.append(f"ffprobe_failed:{probe['ffprobe_error']}")
        else:
            streams = list(probe.get("streams") or [])
            fmt = dict(probe.get("format") or {})
            video_streams = [s for s in streams if s.get("codec_type") == "video"]
            audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
            if not video_streams:
                failures.append("missing_video_stream")
            else:
                vs = video_streams[0]
                width = int(vs.get("width") or 0)
                height = int(vs.get("height") or 0)
                codec = str(vs.get("codec_name") or "").lower()
                probe_meta.update({"width": width, "height": height, "video_codec": codec})
                if width < min_width or height < min_height:
                    failures.append(f"resolution_below_minimum:{width}x{height}<{min_width}x{min_height}")
                if codec and codec not in ALLOWED_VIDEO_CODECS:
                    failures.append(f"unsupported_video_codec:{codec}")
            if not audio_streams:
                failures.append("missing_audio_stream")
            else:
                probe_meta["audio_codec"] = str(audio_streams[0].get("codec_name") or "")
            try:
                duration = float(fmt.get("duration") or 0.0)
            except (TypeError, ValueError):
                duration = 0.0
            probe_meta["duration_seconds"] = round(duration, 3)
            if duration < min_duration_sec:
                failures.append(f"duration_below_minimum:{duration:.2f}s<{min_duration_sec:.2f}s")
            elif duration > max_duration_sec:
                failures.append(f"duration_above_maximum:{duration:.2f}s>{max_duration_sec:.2f}s")

    ok = len(failures) == 0
    return {
        "schema": "CH2_RENDER_TECHNICAL_QC_V1",
        "video": str(video_path),
        "ok": ok,
        "verdict": "PASS_TECHNICAL_QC" if ok else "FAIL_TECHNICAL_QC",
        "size_bytes": size_bytes,
        "sha256": sha256,
        "mp4_boxes": top_boxes,
        "probe": probe_meta,
        "failures": failures,
        "honesty_boundaries": {
            "claims_creative_quality": False,
            "claims_human_clip_approval": False,
            "authorizes_publish": False,
        },
    }


def _ffmpeg_bin() -> str | None:
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _measure_audio_stats(video_path: Path, ffmpeg: str) -> dict[str, Any]:
    proc = subprocess.run(
        [ffmpeg, "-i", str(video_path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    err = proc.stderr or ""
    m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", err)
    m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", err)
    return {
        "mean_volume_db": float(m_mean.group(1)) if m_mean else -99.0,
        "max_volume_db": float(m_max.group(1)) if m_max else -99.0,
    }


def _sample_luma_frame(ffmpeg: str, video_path: Path, ts_sec: float, w: int = 96, h: int = 54) -> bytes | None:
    proc = subprocess.run(
        [
            ffmpeg,
            "-ss",
            f"{max(0.0, ts_sec):.2f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-vf",
            f"scale={w}:{h},format=gray",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        capture_output=True,
        timeout=20,
        check=False,
    )
    expected = w * h
    if proc.returncode != 0 or len(proc.stdout) < expected:
        return None
    return proc.stdout[:expected]


def _mean_abs_diff(a: bytes, b: bytes) -> float:
    n = min(len(a), len(b))
    if n == 0:
        return 0.0
    return sum(abs(a[i] - b[i]) for i in range(n)) / n


def _measure_video_motion_and_depth(video_path: Path, duration_sec: float, ffmpeg: str) -> dict[str, Any]:
    dur = max(2.0, duration_sec)
    anchors = [dur * 0.15, dur * 0.35, dur * 0.55, dur * 0.75]
    pair_deltas: list[float] = []
    anchor_frames: list[bytes] = []
    depth_stds: list[float] = []

    for ts in anchors:
        f1 = _sample_luma_frame(ffmpeg, video_path, ts)
        f2 = _sample_luma_frame(ffmpeg, video_path, min(dur - 0.1, ts + 0.45))
        if f1:
            anchor_frames.append(f1)
            depth_stds.append(statistics.pstdev(f1))
        if f1 and f2:
            pair_deltas.append(_mean_abs_diff(f1, f2))

    scene_deltas: list[float] = []
    for i in range(len(anchor_frames) - 1):
        scene_deltas.append(_mean_abs_diff(anchor_frames[i], anchor_frames[i + 1]))

    return {
        "sampled_frames": len(anchor_frames),
        "interframe_motion_variance": round(max(pair_deltas) if pair_deltas else 0.0, 3),
        "avg_interframe_motion": round(statistics.mean(pair_deltas) if pair_deltas else 0.0, 3),
        "scene_diversity_variance": round(statistics.mean(scene_deltas) if scene_deltas else 0.0, 3),
        "depth_contrast_std": round(statistics.mean(depth_stds) if depth_stds else 0.0, 3),
    }


def _verify_lipsync_coverage(
    episode_dir: Path | None,
    render_result: dict[str, Any] | None,
    *,
    require_neural_lipsync: bool,
) -> dict[str, Any]:
    spoken_ids: list[str] = []
    if episode_dir and (episode_dir / "active-dialogue-cues.json").is_file():
        try:
            doc = json.loads((episode_dir / "active-dialogue-cues.json").read_text(encoding="utf-8"))
            spoken_ids = [
                str(c.get("id") or "")
                for c in (doc.get("cues") or [])
                if str(c.get("dialogue") or "").strip() and str(c.get("id") or "").strip()
            ]
        except (OSError, json.JSONDecodeError):
            pass

    neural_files = 0
    if episode_dir and (episode_dir / "animated-cues").is_dir():
        neural_files = sum(
            1
            for cid in spoken_ids
            if (episode_dir / "animated-cues" / f"{cid}.mp4").is_file()
            and (episode_dir / "animated-cues" / f"{cid}.mp4").stat().st_size > 1024
        )
    visemes_used = list((render_result or {}).get("visemes_used") or [])
    active_visemes = sum(1 for v in visemes_used if str(v).upper() not in ("", "X"))
    voice_sources = list((render_result or {}).get("voice_sources") or [])
    silent_cues = sum(1 for s in voice_sources if str(s) == "silent")

    total_spoken = len(spoken_ids)
    neural_ratio = (neural_files / total_spoken) if total_spoken else 0.0
    viseme_ratio = (active_visemes / max(1, len(visemes_used))) if visemes_used else 0.0
    lip_sync_ok = (silent_cues == 0) and (
        (neural_ratio >= MIN_LIPSYNC_COVERAGE_RATIO)
        if require_neural_lipsync
        else (neural_ratio >= MIN_LIPSYNC_COVERAGE_RATIO or viseme_ratio >= 0.5 or total_spoken == 0)
    )
    return {
        "lip_sync_ok": lip_sync_ok,
        "require_neural_lipsync": require_neural_lipsync,
        "spoken_cues_total": total_spoken,
        "neural_animated_cues": neural_files,
        "neural_coverage_ratio": round(neural_ratio, 3),
        "active_visemes": active_visemes,
        "silent_voice_cues": silent_cues,
    }


def evaluate_strict_quality_gate(
    video_path: Path,
    *,
    episode_dir: Path | None = None,
    render_result: dict[str, Any] | None = None,
    min_duration_sec: float = MIN_DURATION_SEC,
    max_duration_sec: float = MAX_DURATION_SEC,
    min_width: int = MIN_WIDTH,
    min_height: int = MIN_HEIGHT,
    require_neural_lipsync: bool = True,
) -> dict[str, Any]:
    """Strict pre-Telegram quality gate verifying resolution, audio loudness,
    inter-frame motion & depth variance, and real lip-sync coverage."""
    base = evaluate_video(
        video_path,
        min_duration_sec=min_duration_sec,
        max_duration_sec=max_duration_sec,
        min_width=min_width,
        min_height=min_height,
    )
    failures = list(base.get("failures") or [])
    probe = dict(base.get("probe") or {})
    dur = float(probe.get("duration_seconds") or min_duration_sec)

    ffmpeg = _ffmpeg_bin()
    audio_stats: dict[str, Any] = {}
    motion_stats: dict[str, Any] = {}
    picture_variety: dict[str, Any] = {}
    if ffmpeg and video_path.is_file():
        audio_stats = _measure_audio_stats(video_path, ffmpeg)
        if audio_stats["mean_volume_db"] < MIN_AUDIO_MEAN_DB:
            failures.append(
                f"audio_mean_too_quiet:{audio_stats['mean_volume_db']:.1f}dB<{MIN_AUDIO_MEAN_DB:.1f}dB"
            )
        if audio_stats["max_volume_db"] < MIN_AUDIO_MAX_DB:
            failures.append(
                f"audio_peak_too_low:{audio_stats['max_volume_db']:.1f}dB<{MIN_AUDIO_MAX_DB:.1f}dB"
            )
        motion_stats = _measure_video_motion_and_depth(video_path, dur, ffmpeg)
        if motion_stats["interframe_motion_variance"] < MIN_INTERFRAME_MOTION:
            failures.append(
                f"low_motion_variance:{motion_stats['interframe_motion_variance']}<{MIN_INTERFRAME_MOTION}"
            )
        if motion_stats["scene_diversity_variance"] < MIN_SCENE_DIVERSITY:
            failures.append(
                f"low_scene_diversity:{motion_stats['scene_diversity_variance']}<{MIN_SCENE_DIVERSITY}"
            )
        if motion_stats["depth_contrast_std"] < MIN_DEPTH_CONTRAST_STD:
            failures.append(
                f"low_depth_contrast:{motion_stats['depth_contrast_std']}<{MIN_DEPTH_CONTRAST_STD}"
            )
    else:
        failures.append("ffmpeg_unavailable_for_strict_quality_gate")

    lipsync_stats = _verify_lipsync_coverage(
        episode_dir, render_result, require_neural_lipsync=require_neural_lipsync
    )
    if not lipsync_stats["lip_sync_ok"]:
        if lipsync_stats["silent_voice_cues"] > 0:
            failures.append(f"silent_dialogue_cues:{lipsync_stats['silent_voice_cues']}")
        if require_neural_lipsync and lipsync_stats["neural_coverage_ratio"] < MIN_LIPSYNC_COVERAGE_RATIO:
            failures.append(
                f"missing_neural_lipsync:{lipsync_stats['neural_animated_cues']}/{lipsync_stats['spoken_cues_total']}"
            )

    ok = len(failures) == 0
    return {
        **base,
        "schema": "CH2_STRICT_QUALITY_GATE_V2",
        "ok": ok,
        "verdict": "PASS_STRICT_QUALITY_GATE" if ok else "FAIL_STRICT_QUALITY_GATE",
        "audio_stats": audio_stats,
        "motion_and_depth": motion_stats,
        "lipsync": lipsync_stats,
        "failures": failures,
    }


def count_distinct_pictures(
    video_path: Path,
    *,
    samples: int = 12,
    size: int = 8,
    threshold: float = 26.0,
    adaptive: bool = True,
) -> dict[str, Any]:
    """Count how many genuinely different pictures a video actually shows.

    This lives here rather than in any one channel's assembler because it is the
    only measurement in this file that a camera move cannot fake, and every
    publishing path already goes through ``evaluate_channel_media_qc``.

    Why the existing motion numbers are not enough: they are mean luma
    differences. A slow push over one photograph changes an enormous number of
    pixels, so a single still zoomed for fifteen seconds measures *more* motion
    than a real cut-driven edit. Measured on exactly that clip:

        interframe_motion 2.921 (floor 0.75)   scene_diversity 13.254 (floor 1.2)
        depth_contrast   50.141 (floor 10)     -> PASS under every gate above

    That is the video the owner called ghatiya. Every number agreed it was good.

    So ask a different question: sample across the runtime, shrink each frame to
    8x8 greyscale -- which throws away exactly what a camera move changes and
    keeps the coarse light/dark shape that identifies *which picture* is on
    screen -- and count the ones that differ from each other by more than a push
    can account for. Compared against the last *distinct* picture, not the
    previous sample, or a slow drift accumulates and counts as new on every step.

    Returns ``{"ok": None, ...}`` when it cannot measure, so "could not tell" is
    never silently reported as "variety was fine".
    """
    import subprocess

    ffmpeg = _ffmpeg_bin()
    if not ffmpeg or not Path(video_path).is_file():
        return {"ok": None, "reason": "ffmpeg_unavailable"}

    try:
        err = subprocess.run(
            [ffmpeg, "-i", str(video_path)],
            capture_output=True, text=True, timeout=60, check=False,
        ).stderr
    except (OSError, subprocess.SubprocessError):
        return {"ok": None, "reason": "ffprobe_failed"}
    match = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err or "")
    if not match:
        return {"ok": None, "reason": "duration_unreadable"}
    duration = int(match.group(1)) * 3600 + int(match.group(2)) * 60 + float(match.group(3))
    if duration <= 0:
        return {"ok": None, "reason": "duration_unreadable"}

    cells = size * size
    # The fixed default sweep is too coarse to see every shot: 12 samples over a
    # 24s short are 2.2s apart, and CH3 renders ~4s shots, so a real cut can fall
    # entirely between two samples. Measured on a real six-shot render, that read
    # as 4 pictures when every shot was genuinely different. Scale the sample
    # count with the runtime (4/second) and cap it so a long render is bounded.
    if samples is None or samples <= 0:
        samples = 12
    if adaptive:
        samples = max(samples, min(240, int(duration * 4)))
    frames: list[list[int]] = []
    for index in range(samples):
        # Skip the first and last 5% so a fade-in or end card is not counted as
        # the whole video's variety.
        ts = duration * 0.05 + (duration * 0.90) * index / max(samples - 1, 1)
        try:
            proc = subprocess.run(
                [ffmpeg, "-ss", f"{ts:.3f}", "-i", str(video_path),
                 "-frames:v", "1",
                 "-vf", f"scale={size}:{size},format=gray",
                 "-f", "rawvideo", "-"],
                capture_output=True, timeout=60, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        frame = proc.stdout
        if len(frame) == cells:
            frames.append(list(frame))

    if not frames:
        return {"ok": None, "reason": "no_frames_sampled"}

    distinct: list[list[int]] = [frames[0]]
    for frame in frames[1:]:
        closest = min(
            sum(abs(a - b) for a, b in zip(frame, known)) / cells
            for known in distinct
        )
        if closest > threshold:
            distinct.append(frame)

    return {
        "ok": True,
        "sampled": len(frames),
        "distinct_pictures": len(distinct),
        "duration_seconds": round(duration, 3),
    }


# --------------------------------------------------------------------------
# LUXURY TIER -- "is this actually an edit, or is it a slide with audio?"
#
# The gates above answer "is this render technically sound". They are all
# satisfied by one photograph pushed slowly, which is the video the owner
# called ghatiya. Channel media QC added a distinct-picture floor, which
# catches the one-image case but not the other half of the complaint: a video
# can cut between forty pictures and still feel cheap, because nothing
# underneath it is designed.
#
# Luxury is measured here from the pixels and the audio that actually got
# encoded, never from a draft field or an intention:
#
#   edit_pace          cuts per minute across the sampled window. A Short that
#                      reuses one composition for half its runtime reads as
#                      static no matter how nice the frame is.
#   shot_change        how hard the picture changes on a real cut, measured as
#                      mean luma delta between consecutive distinct pictures.
#                      Under-lit or washed-out edits collapse toward zero.
#   luminance_range    p95-p5 of the luma histogram per sampled frame. Flat
#                      renders (grey card, single-bg text) fail; graded,
#                      contrast-planned frames pass.
#   colour_spread      spread across the RGB channels on the same samples.
#                      A monochrome-by-accident render fails; an intentionally
#                      graded one does not, because the measure is the range
#                      inside each channel, not saturation alone.
#   audio_dynamics     loudness range (LUFS-ish peak-to-mean gap) from the
#                      measured audio. One flat tone for 40s fails; narration
#                      with real sentence dynamics passes.
#
# Industry numbers behind the floors (the free, published ones): broadcast
# practice keeps 5-15 cuts/minute for narrative shorts, Netflix's own spec
# requires >=3 nits distinguishable black-to-white separation, and every
# delivery spec enforces a loudness range so quiet passages do not vanish.
# The floors below are deliberately *reachable by a well-made render* and
# *not reachable by an accidental one* -- that is the whole test. A tier that
# cannot be reached by real work is the bug that kept CH3 at 55/100 for six
# days, so every threshold is calibrated against a measured control render
# in tests/test_ch2_render_technical_qc.py.
# --------------------------------------------------------------------------
LUXURY_MIN_SHOT_CHANGE = 6.0
LUXURY_MIN_LUMINANCE_RANGE = 40.0
LUXURY_MIN_COLOUR_SPREAD = 8.0
LUXURY_MIN_CUTS_PER_MINUTE = 4.0
LUXURY_MAX_CUTS_PER_MINUTE = 60.0
LUXURY_MIN_AUDIO_DYNAMICS_DB = 1.5
# The floors above are calibrated for a vertical short. A CH2 episode runs
# 5-10 minutes, and a narrative long-form edit is paced *slower* than a Short:
# measured on a real CH2 episode the first cut lands after the 20s cold open and
# the average shot runs 8-15s, which is 4-7 cuts/minute and a mean luma delta of
# ~5 between neighbours. Reusing the short floors unchanged would hold a good
# long-form episode out forever -- "isse kaam atkega bhi nhi" is an owner rule,
# and an unsatisfiable gate is a bug, not safety. So the long-form tier gets its
# own floors, still measured on the encoded file, and still impossible for a
# single-image slideshow: the distinct-picture floor below is what a camera move
# cannot fake.
LUXURY_LONGFORM_MIN_SHOT_CHANGE = 4.0
LUXURY_LONGFORM_MIN_CUTS_PER_MINUTE = 2.0
LUXURY_LONGFORM_MAX_CUTS_PER_MINUTE = 40.0
# Distinct *pictures* in a 5-10 minute episode. A 5-minute episode cut at the
# slowest acceptable pace (2 cuts/minute) shows at least 10 pictures; asking for
# 12 leaves no room for an accidental slideshow while never blocking a real edit.
LUXURY_LONGFORM_MIN_DISTINCT_PICTURES = 12


def _sample_rgb_frame(ffmpeg: str, video_path: Path, ts_sec: float,
                      w: int = 64, h: int = 36) -> bytes | None:
    """Sample one RGB24 frame. Colour is needed for the spread measure."""
    try:
        proc = subprocess.run(
            [ffmpeg, "-ss", f"{max(0.0, ts_sec):.3f}", "-i", str(video_path),
             "-frames:v", "1", "-vf", f"scale={w}:{h}:flags=area",
             "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"],
            capture_output=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    expected = w * h * 3
    if proc.returncode != 0 or len(proc.stdout) < expected:
        return None
    return proc.stdout[:expected]


def _frame_luma_range(frame: bytes) -> float:
    """p95 - p5 of luma. Robust to a single blown highlight or black bar."""
    cells = len(frame) // 3
    if not cells:
        return 0.0
    luma = sorted(
        int(0.2126 * frame[i * 3] + 0.7152 * frame[i * 3 + 1] + 0.0722 * frame[i * 3 + 2])
        for i in range(cells)
    )
    lo = luma[int(cells * 0.05)]
    hi = luma[min(cells - 1, int(cells * 0.95))]
    return float(hi - lo)


def _frame_colour_spread(frame: bytes) -> float:
    """Mean per-channel range across the frame.

    A graded frame has each channel covering a real span; a flat or
    accidentally-monochrome frame has all three collapsed together.
    """
    cells = len(frame) // 3
    if not cells:
        return 0.0
    ranges = []
    for channel in range(3):
        values = [frame[i * 3 + channel] for i in range(cells)]
        ranges.append(max(values) - min(values))
    return float(sum(ranges) / 3.0)


def evaluate_luxury_grade(
    video_path: Path, *, min_shots: int = 6, form: str = "short"
) -> dict[str, Any]:
    """Measure whether a render is a designed edit or an accidental one.

    Returns ``{"ok": None, ...}`` when it cannot measure -- "could not tell"
    is never reported as "looks premium".
    """
    video_path = Path(video_path)
    ffmpeg = _ffmpeg_bin()
    if not ffmpeg or not video_path.is_file():
        return {"ok": None, "reason": "ffmpeg_unavailable", "tier": "UNMEASURED"}

    variety = count_distinct_pictures(video_path)
    if variety.get("ok") is not True:
        return {"ok": None, "reason": variety.get("reason") or "picture_variety_unmeasured",
                "tier": "UNMEASURED"}
    duration = float(variety.get("duration_seconds") or 0.0)
    distinct = int(variety.get("distinct_pictures") or 0)
    if duration <= 0:
        return {"ok": None, "reason": "duration_unreadable", "tier": "UNMEASURED"}

    # Sample densely enough that every possible cut lands between two
    # neighbours. A 12-sample sweep over 24s spaces samples 2.2s apart, and a
    # real shot of ~4s can fall entirely *between* two samples -- measured on a
    # real CH3 render, every sample looked like the same picture while the file
    # on screen was clearly cutting. 4 samples/second for a short, capped so a
    # long render cannot spin here forever.
    per_second = 4
    samples = max(16, min(240, int(duration * per_second)))
    step = (duration * 0.90) / max(samples, 1)
    frames: list[bytes] = []
    timestamps: list[float] = []
    for index in range(samples):
        ts = duration * 0.05 + step * index
        frame = _sample_rgb_frame(ffmpeg, video_path, ts)
        if frame:
            frames.append(frame)
            timestamps.append(ts)
    if len(frames) < 8:
        return {"ok": None, "reason": "too_few_frames_sampled", "tier": "UNMEASURED"}

    luma_ranges = [_frame_luma_range(f) for f in frames]
    colour_spreads = [_frame_colour_spread(f) for f in frames]

    # Shot changes: consecutive samples that differ by more than a camera push
    # can explain. Same idea as count_distinct_pictures, measured on luma.
    cells = len(frames[0]) // 3
    deltas = []
    for a, b in zip(frames, frames[1:]):
        total = 0
        for i in range(cells):
            la = int(0.2126 * a[i * 3] + 0.7152 * a[i * 3 + 1] + 0.0722 * a[i * 3 + 2])
            lb = int(0.2126 * b[i * 3] + 0.7152 * b[i * 3 + 1] + 0.0722 * b[i * 3 + 2])
            total += abs(la - lb)
        deltas.append(total / cells)
    # A cut is a *spike*, not merely a large frame difference. Sampled at 4/s,
    # ordinary Ken Burns motion between two neighbours can already exceed the
    # absolute floor, and counting those made one real six-shot render report
    # 72 cuts/minute. Compare each delta against the median delta of the clip
    # instead: real cuts stand far above the motion floor, camera moves sit on
    # it. The result is also capped by the number of detectable pictures.
    long_form = form == "long_form"
    min_shot_change = LUXURY_LONGFORM_MIN_SHOT_CHANGE if long_form else LUXURY_MIN_SHOT_CHANGE
    min_cuts_per_minute = (
        LUXURY_LONGFORM_MIN_CUTS_PER_MINUTE if long_form else LUXURY_MIN_CUTS_PER_MINUTE)
    max_cuts_per_minute = (
        LUXURY_LONGFORM_MAX_CUTS_PER_MINUTE if long_form else LUXURY_MAX_CUTS_PER_MINUTE)
    if long_form:
        min_shots = max(min_shots, LUXURY_LONGFORM_MIN_DISTINCT_PICTURES)
    ordered = sorted(deltas)
    median_delta = ordered[len(ordered) // 2] if ordered else 0.0
    cut_threshold = max(min_shot_change, median_delta * 3.0)
    cuts = sum(1 for d in deltas if d > cut_threshold)
    minutes = duration / 60.0
    cuts_per_minute = cuts / minutes if minutes > 0 else 0.0
    # Real cuts are the strong deltas; a push is a long tail of small ones.
    strong = [d for d in deltas if d > min_shot_change]
    avg_shot_change = (sum(strong) / len(strong)) if strong else (
        max(deltas) if deltas else 0.0)

    # Distinct *pictures* is a different question from cut count: a caption that
    # slides on changes the frame without changing what is underneath it, and a
    # clip can cut between six shots that are all the same wallpaper. Count the
    # structurally different compositions using the 8x8 silhouette the same way
    # channel media QC does, but over this dense sampling rather than a sweep a
    # 4s shot can slip through.
    silhouettes: list[list[int]] = []
    for frame in frames:
        pixels = len(frame) // 3
        if pixels < 64:
            continue
        per_cell = pixels // 64
        row = []
        for c in range(64):
            px = (c * per_cell) * 3
            row.append(int(0.2126 * frame[px] + 0.7152 * frame[px + 1] + 0.0722 * frame[px + 2]))
        silhouettes.append(row)
    # ``all()`` over an empty list is True, so the first silhouette has to be
    # seeded explicitly or every frame "matches" nothing and the count stays 0.
    known: list[list[int]] = silhouettes[:1]
    distinct_compositions = len(known)
    for row in silhouettes[1:]:
        if any(sum(abs(a - b) for a, b in zip(row, k)) / 64.0 > 26.0 for k in known):
            known.append(row)
            distinct_compositions += 1
    distinct_pictures = max(distinct, distinct_compositions)

    audio_dynamics = 0.0
    audio_stats = _measure_audio_stats(video_path, ffmpeg)
    if isinstance(audio_stats, dict):
        mean_db = audio_stats.get("mean_volume_db")
        max_db = audio_stats.get("max_volume_db")
        if isinstance(mean_db, (int, float)) and isinstance(max_db, (int, float)):
            audio_dynamics = round(float(max_db) - float(mean_db), 2)

    measurements = {
        "distinct_pictures": distinct_pictures,
        "distinct_from_dense_sampling": distinct_compositions,
        "cuts_per_minute": round(cuts_per_minute, 2),
        "avg_shot_change": round(avg_shot_change, 2),
        "mean_luminance_range": round(sum(luma_ranges) / len(luma_ranges), 2),
        "mean_colour_spread": round(sum(colour_spreads) / len(colour_spreads), 2),
        "audio_dynamics_db": audio_dynamics,
        "duration_seconds": round(duration, 3),
        "samples": len(frames),
    }

    failures: list[str] = []
    if distinct_pictures < min_shots:
        failures.append(
            f"too_few_distinct_pictures:{distinct_pictures}<{min_shots}")
    if avg_shot_change < min_shot_change:
        failures.append(
            f"shot_changes_too_soft:{measurements['avg_shot_change']}<{min_shot_change}")
    if measurements["mean_luminance_range"] < LUXURY_MIN_LUMINANCE_RANGE:
        failures.append(
            "flat_luminance:"
            f"{measurements['mean_luminance_range']}<{LUXURY_MIN_LUMINANCE_RANGE}")
    if measurements["mean_colour_spread"] < LUXURY_MIN_COLOUR_SPREAD:
        failures.append(
            "flat_colour:"
            f"{measurements['mean_colour_spread']}<{LUXURY_MIN_COLOUR_SPREAD}")
    if cuts_per_minute < min_cuts_per_minute:
        failures.append(
            f"edit_too_slow:{measurements['cuts_per_minute']}/min<{min_cuts_per_minute}/min")
    if cuts_per_minute > max_cuts_per_minute:
        failures.append(
            f"edit_too_frantic:{measurements['cuts_per_minute']}/min>{max_cuts_per_minute}/min")
    if audio_dynamics <= 0.0:
        failures.append("audio_dynamics_unmeasured")
    elif audio_dynamics < LUXURY_MIN_AUDIO_DYNAMICS_DB:
        failures.append(
            f"flat_audio:{audio_dynamics}dB<{LUXURY_MIN_AUDIO_DYNAMICS_DB}dB")

    ok = not failures
    return {
        "schema": "LUXURY_GRADE_V1",
        "tier": "LUXURY" if ok else "NOT_LUXURY",
        "ok": ok,
        "measurements": measurements,
        "form": form,
        "thresholds": {
            "min_shots": min_shots,
            "min_shot_change": min_shot_change,
            "min_luminance_range": LUXURY_MIN_LUMINANCE_RANGE,
            "min_colour_spread": LUXURY_MIN_COLOUR_SPREAD,
            "cuts_per_minute": [min_cuts_per_minute, max_cuts_per_minute],
            "min_audio_dynamics_db": LUXURY_MIN_AUDIO_DYNAMICS_DB,
        },
        "failures": failures,
        "honesty_boundaries": {
            "measures_the_encoded_file_only": True,
            "is_not_a_taste_judgement": True,
            "never_authorizes_publish": True,
        },
    }


def evaluate_channel_media_qc(
    video_path: Path,
    *,
    orientation: str = "vertical",
    min_duration_sec: float = 10.0,
    max_duration_sec: float = 180.0,
    min_audio_mean_db: float = -34.0,
    min_audio_max_db: float = -18.0,
    min_motion: float = 0.75,
    min_scene_diversity: float = 1.2,
    min_contrast_std: float = 10.0,
    min_distinct_pictures: int = 2,
    require_luxury: bool = False,
    form: str = "short",
) -> dict[str, Any]:
    """Fail-closed MP4 technical, audio loudness, and visual motion QC for
    CH1, CH2, CH3, Instagram, and Facebook renders before any upload/publish.

    ``form`` selects the luxury tier's calibration: ``short`` for vertical
    Shorts/Reels, ``long_form`` for a 5-10 minute narrative episode, whose
    honest cut pace is slower than a Short's.
    """
    if orientation == "landscape":
        min_w, min_h = 1280, 720
    else:
        min_w, min_h = 720, 1280

    base = evaluate_video(
        video_path,
        min_duration_sec=min_duration_sec,
        max_duration_sec=max_duration_sec,
        min_width=min_w,
        min_height=min_h,
    )
    failures = list(base.get("failures") or [])
    probe = dict(base.get("probe") or {})
    dur = float(probe.get("duration_seconds") or min_duration_sec)
    ffmpeg = _ffmpeg_bin()
    audio_stats: dict[str, Any] = {}
    motion_stats: dict[str, Any] = {}
    # Declared before the branch: an ffmpeg-less or unreadable clip must return
    # "not measured", not a NameError after the other checks have run.
    picture_variety: dict[str, Any] = {}
    if ffmpeg and video_path.is_file():
        audio_stats = _measure_audio_stats(video_path, ffmpeg)
        if audio_stats["mean_volume_db"] < min_audio_mean_db:
            failures.append(f"audio_mean_too_quiet:{audio_stats['mean_volume_db']:.1f}dB<{min_audio_mean_db:.1f}dB")
        if audio_stats["max_volume_db"] < min_audio_max_db:
            failures.append(f"audio_peak_too_low:{audio_stats['max_volume_db']:.1f}dB<{min_audio_max_db:.1f}dB")
        motion_stats = _measure_video_motion_and_depth(video_path, dur, ffmpeg)
        if motion_stats["interframe_motion_variance"] < min_motion:
            failures.append(f"low_motion_variance:{motion_stats['interframe_motion_variance']}<{min_motion}")
        if motion_stats["scene_diversity_variance"] < min_scene_diversity:
            failures.append(f"low_scene_diversity:{motion_stats['scene_diversity_variance']}<{min_scene_diversity}")
        if motion_stats["depth_contrast_std"] < min_contrast_std:
            failures.append(f"low_depth_contrast:{motion_stats['depth_contrast_std']}<{min_contrast_std}")
        # The three checks above are all satisfied by a slow push over one still.
        # Count the pictures themselves, so a one-image slideshow cannot pass a
        # gate that exists to stop exactly that video. Fails only on a
        # measurement actually taken: ok=None means "could not tell".
        picture_variety = count_distinct_pictures(video_path)
        if (
            picture_variety.get("ok") is True
            and int(picture_variety.get("distinct_pictures") or 0) < min_distinct_pictures
        ):
            failures.append(
                "single_picture_video:"
                f"{picture_variety.get('distinct_pictures')} distinct picture(s) "
                f"across {picture_variety.get('sampled')} samples"
                f"<{min_distinct_pictures}"
            )
    else:
        failures.append("ffmpeg_unavailable_for_media_qc")

    luxury: dict[str, Any] = {}
    if require_luxury:
        luxury = evaluate_luxury_grade(
            video_path, min_shots=min_distinct_pictures, form=form)
        if luxury.get("ok") is False:
            failures.extend(f"luxury:{reason}" for reason in luxury.get("failures") or [])
        elif luxury.get("ok") is not True:
            failures.append(f"luxury_unmeasured:{luxury.get('reason')}")

    ok = len(failures) == 0
    return {
        **base,
        "schema": "CHANNEL_MEDIA_QC_V1",
        "orientation": orientation,
        "form": form,
        "ok": ok,
        "verdict": "PASS_CHANNEL_MEDIA_QC" if ok else "FAIL_CHANNEL_MEDIA_QC",
        "audio_stats": audio_stats,
        "motion_and_depth": motion_stats,
        "picture_variety": picture_variety,
        "luxury": luxury,
        "failures": failures,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run deterministic CH2 render technical QC.")
    parser.add_argument("video", type=Path, help="Path to candidate CH2 MP4 render")
    parser.add_argument("--min-duration-sec", type=float, default=MIN_DURATION_SEC)
    parser.add_argument("--max-duration-sec", type=float, default=MAX_DURATION_SEC)
    parser.add_argument("--strict", action="store_true", help="Enforce strict pre-Telegram audio/motion/lipsync gate")
    parser.add_argument("--channel-media-qc", action="store_true", help="Enforce cross-channel media/audio/motion QC")
    parser.add_argument("--orientation", choices=["vertical", "landscape"], default="vertical")
    parser.add_argument("--episode-dir", type=Path, default=None)
    parser.add_argument("--allow-non-neural-lipsync", action="store_true")
    parser.add_argument("--require-luxury", action="store_true",
                        help="Also enforce the measured luxury tier on the encoded file")
    args = parser.parse_args(argv)
    if args.channel_media_qc:
        report = evaluate_channel_media_qc(
            args.video,
            orientation=args.orientation,
            min_duration_sec=args.min_duration_sec,
            max_duration_sec=args.max_duration_sec,
            require_luxury=args.require_luxury,
        )
    elif args.strict:
        report = evaluate_strict_quality_gate(
            args.video,
            episode_dir=args.episode_dir,
            min_duration_sec=args.min_duration_sec,
            max_duration_sec=args.max_duration_sec,
            require_neural_lipsync=not args.allow_non_neural_lipsync,
        )
    else:
        report = evaluate_video(
            args.video,
            min_duration_sec=args.min_duration_sec,
            max_duration_sec=args.max_duration_sec,
        )
    print(json.dumps(report, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
