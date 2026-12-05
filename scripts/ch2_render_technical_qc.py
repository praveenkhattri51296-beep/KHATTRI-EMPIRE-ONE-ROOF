#!/usr/bin/env python3
"""Deterministic CH2 render technical QC.

Validates a candidate CH2 video file before any upload gate:
  - file exists, is a regular file, and is non-empty
  - valid ISO BMFF / MP4 signature ('ftyp' at byte offset 4) and 'moov' atom scan
  - SHA-256 digest computed deterministically
  - when ffprobe is available on PATH, verifies video + audio streams,
    minimum 1280x720 resolution, and duration bounds.

Never claims visual quality, human review, or publish authority.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any

MIN_FILE_BYTES = 1024
MIN_WIDTH = 1280
MIN_HEIGHT = 720
MIN_DURATION_SEC = 180.0
MAX_DURATION_SEC = 1800.0
ALLOWED_VIDEO_CODECS = {"h264", "hevc", "h265", "vp9", "av1"}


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


def _run_ffprobe(path: Path) -> dict[str, Any] | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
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


def evaluate_video(
    video_path: Path,
    *,
    min_duration_sec: float = MIN_DURATION_SEC,
    max_duration_sec: float = MAX_DURATION_SEC,
    min_bytes: int = MIN_FILE_BYTES,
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
    if probe is not None:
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
                if width < MIN_WIDTH or height < MIN_HEIGHT:
                    failures.append(f"resolution_below_720p:{width}x{height}")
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run deterministic CH2 render technical QC.")
    parser.add_argument("video", type=Path, help="Path to candidate CH2 MP4 render")
    parser.add_argument("--min-duration-sec", type=float, default=MIN_DURATION_SEC)
    parser.add_argument("--max-duration-sec", type=float, default=MAX_DURATION_SEC)
    args = parser.parse_args(argv)
    report = evaluate_video(
        args.video,
        min_duration_sec=args.min_duration_sec,
        max_duration_sec=args.max_duration_sec,
    )
    print(json.dumps(report, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
