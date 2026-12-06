#!/usr/bin/env python3
"""Audio -> mouth-shape (viseme) timing engine. A CPU-only, no-API-key,
no-GPU substitute for rhubarb-lip-sync for environments where that tool's
compiled binary cannot be fetched or built (see
docs/CH3-IG-FB-VIRAL-QUALITY-TOOLING-RESEARCH.md).

What this is: a real, deterministic signal-processing pipeline. It decodes a
WAV file to mono PCM (stdlib `wave`, no ffmpeg needed for WAV itself), computes
a short-window RMS loudness envelope with `numpy`, and buckets each window
into one of a small set of mouth shapes by loudness, with hysteresis so the
mouth does not flicker between frames for a single sustained sound.

What this is NOT: it is not phoneme-accurate like rhubarb-lip-sync (which
uses real speech-recognition alignment) or viseme-accurate like MuseTalk
(which does GPU-based lip generation from video). This is an honest,
amplitude-based approximation -- good enough to drive a simple 2D
open/narrow/closed mouth-swap animation, not a studio-grade lip sync. The
module name and docstring say so on purpose so no later caller mistakes this
for phoneme-level accuracy.

Output shape (list of cues) deliberately mirrors rhubarb-lip-sync's own
`mouthCues` JSON shape (`start`, `end`, `value`) so a future swap to the real
rhubarb binary (once reachable on the owner's own machine) does not require
changing any downstream renderer code -- only this module would be replaced.
"""
from __future__ import annotations

import json
import sys
import wave
from pathlib import Path
from typing import Any

# rhubarb-lip-sync's own viseme alphabet (A-H, plus X for silence) -- reused
# here only as agreed label names, not reused code, since rhubarb's binary
# itself is unreachable in a locked-down sandbox. Collapsed to the subset an
# amplitude-only signal can honestly distinguish: silence, narrow, and wide.
VISEME_SILENCE = "X"
VISEME_NARROW = "C"  # closed/narrow mouth, quiet or consonant-like sound
VISEME_WIDE = "D"  # open mouth, loud vowel-like sound

WINDOW_SECONDS = 0.08  # ~12.5 fps mouth-cue resolution; plenty for a 2D swap
SILENCE_RMS_FLOOR = 0.015  # normalized RMS (0..1) below which we call it silence
WIDE_RMS_THRESHOLD = 0.35  # normalized RMS above which we call it a wide/open mouth


def _read_wav_mono_float(path: Path) -> tuple[Any, int]:
    """Read a WAV file as a float32 numpy array in [-1, 1], plus sample rate.

    Only depends on the stdlib `wave` module for the container and `numpy`
    for the sample math -- no ffmpeg/external binary needed for WAV input.
    Raises ValueError on anything that isn't readable PCM WAV; callers must
    treat that as "no timing available", never as silence.
    """
    import numpy as np

    with wave.open(str(path), "rb") as wf:
        n_channels = wf.getnchannels()
        sample_width = wf.getsampwidth()
        framerate = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if sample_width == 1:
        # 8-bit WAV is unsigned
        data = np.frombuffer(raw, dtype=np.uint8).astype(np.float32)
        data = (data - 128.0) / 128.0
    elif sample_width == 2:
        data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sample_width == 4:
        data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"unsupported WAV sample width: {sample_width}")

    if n_channels > 1:
        data = data.reshape(-1, n_channels).mean(axis=1)

    return data, framerate


def compute_viseme_cues(samples: Any, sample_rate: int) -> list[dict[str, Any]]:
    """Core algorithm: windowed RMS -> 3-bucket viseme timeline with hysteresis.

    Pure function over in-memory sample data so it is independently testable
    with synthetic (numpy-generated) audio -- no file I/O, no network,
    deterministic given the same input array.
    """
    import numpy as np

    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    if samples.size == 0:
        return []

    window_n = max(1, int(round(WINDOW_SECONDS * sample_rate)))
    n_windows = max(1, int(np.ceil(samples.size / window_n)))

    raw_labels: list[str] = []
    for i in range(n_windows):
        chunk = samples[i * window_n : (i + 1) * window_n]
        if chunk.size == 0:
            rms = 0.0
        else:
            rms = float(np.sqrt(np.mean(np.square(chunk))))
        if rms < SILENCE_RMS_FLOOR:
            raw_labels.append(VISEME_SILENCE)
        elif rms >= WIDE_RMS_THRESHOLD:
            raw_labels.append(VISEME_WIDE)
        else:
            raw_labels.append(VISEME_NARROW)

    # Hysteresis: a single-window blip surrounded by the same other label on
    # both sides is smoothed away, so a mouth does not flicker for one frame.
    smoothed = list(raw_labels)
    for i in range(1, len(smoothed) - 1):
        if smoothed[i - 1] == smoothed[i + 1] and smoothed[i] != smoothed[i - 1]:
            smoothed[i] = smoothed[i - 1]

    # Collapse consecutive same-label windows into start/end cues.
    cues: list[dict[str, Any]] = []
    cur_label = smoothed[0]
    cur_start = 0
    for i in range(1, len(smoothed)):
        if smoothed[i] != cur_label:
            cues.append(
                {
                    "start": round(cur_start * WINDOW_SECONDS, 3),
                    "end": round(i * WINDOW_SECONDS, 3),
                    "value": cur_label,
                }
            )
            cur_label = smoothed[i]
            cur_start = i
    cues.append(
        {
            "start": round(cur_start * WINDOW_SECONDS, 3),
            "end": round(len(smoothed) * WINDOW_SECONDS, 3),
            "value": cur_label,
        }
    )
    return cues


def generate_viseme_timing(wav_path: Path) -> dict[str, Any]:
    """End-to-end: WAV file on disk -> honest result dict.

    Always returns a dict with an explicit "ok" boolean; never raises for a
    missing/unreadable file, so callers (the asset-render engine, tests)
    never need a try/except around this -- they check "ok".
    """
    wav_path = Path(wav_path)
    if not wav_path.is_file():
        return {"ok": False, "reason": "wav_file_missing", "cues": []}
    try:
        samples, sample_rate = _read_wav_mono_float(wav_path)
        cues = compute_viseme_cues(samples, sample_rate)
    except (wave.Error, ValueError, EOFError) as exc:
        return {"ok": False, "reason": f"unreadable_wav:{type(exc).__name__}", "cues": []}
    duration_s = round(samples.size / sample_rate, 3) if sample_rate else 0.0
    return {
        "ok": True,
        "engine": "viseme_timing_engine_v1_amplitude_only",
        "accuracy_note": (
            "amplitude-bucketed approximation, not phoneme-accurate; see module "
            "docstring. Acceptable for a simple 2D mouth-swap, not studio lip sync."
        ),
        "sample_rate": sample_rate,
        "duration_seconds": duration_s,
        "cues": cues,
    }


def extract_visemes(wav_path: Path) -> dict[str, Any]:
    """Caller-friendly adapter: WAV path -> rhubarb-shaped mapping.

    `scripts/ch2_video_assembler.py` (`_master_cue_audio_wav`) and the CH2
    flap2d animator expect a mapping with a literal ``mouthCues`` key, while
    the single source of truth ``generate_viseme_timing`` returns ``cues``.
    Before this adapter existed the assembler's ``viseme_engine.extract_visemes``
    call raised AttributeError inside its own try/except, so ``mouth_cues``
    was ALWAYS empty and the rig2d puppet received zero speech energy (no
    visible mouth/head motion at all). Never raises for missing/unreadable
    files -- check the ``ok`` key.
    """
    res = generate_viseme_timing(wav_path)
    return {
        "ok": bool(res.get("ok")),
        "mouthCues": list(res.get("cues") or []),
        "reason": res.get("reason"),
        "duration_seconds": res.get("duration_seconds"),
    }


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(json.dumps({"ok": False, "reason": "usage: viseme_timing_engine.py <audio.wav>"}))
        return 2
    result = generate_viseme_timing(Path(argv[0]))
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
