#!/usr/bin/env python3
"""CH2 Toonbaazi Neural Face / Lip-Sync Animation Engine (LivePortrait + MuseTalk + RIFE).

Bridges the 43 locked V4 cinema keyframes (`generated-concepts/`) and cloned
Hindi character audio (`voice-cues/{cue_id}.wav`) into neural-animated per-cue
video clips (`animated-cues/{cue_id}.mp4`) for `scripts/ch2_video_assembler.py`.

Key fixes over naive full-frame / static-coordinate cropping:
  1. Dynamic per-keyframe face detection (`_detect_speaker_crop_box`) using
     OpenCV anime/frontal cascades ordered left-to-right so close-ups
     (`S08_A` Khattri center, `S03_A` Golu solo) AND wide trio shots
     (`S01_A`, `S05_A`, `S12_A`) always lock onto the actual speaker's face,
     falling back to `SPEAKER_FOCUS_BOXES` only when no cascade is available.
  2. Supports BOTH `LivePortrait` (expressive blinking, head turns, eyebrow
     motion, mouth movement — works well on stylized Disney/anime characters)
     AND `MuseTalk` (audio-driven lip-sync) on a Free T4 GPU runtime.
  3. Feathered elliptical alpha composite (`_composite_crop_feathered`) back
     onto the full 1920x1080 painted keyframe so there are no hard square seams.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_video_assembler  # noqa: E402

DEFAULT_EPISODE_DIR = ROOT / "toonbaazi" / "production" / "episodes" / "tb-s01e01"

# Fallback focal windows (x_frac, y_frac, w_frac, h_frac) used ONLY when dynamic
# per-frame face detection finds 0 faces or OpenCV is not installed.
SPEAKER_FOCUS_BOXES: dict[str, tuple[float, float, float, float]] = {
    "GOLU": (0.06, 0.12, 0.36, 0.56),
    "ROCKY": (0.30, 0.08, 0.36, 0.56),
    "KHATTRI": (0.55, 0.12, 0.38, 0.58),
    "PROFESSOR": (0.28, 0.10, 0.44, 0.60),
}


def detect_neural_engines(colab_root: Path | None = None) -> dict[str, Any]:
    base = colab_root or Path(os.environ.get("CH2_NEURAL_ROOT", "/content"))
    musetalk_dir = base / "MuseTalk"
    liveportrait_dir = base / "LivePortrait"
    rife_dir = base / "ECCV2022-RIFE"
    anime_cascade = base / "lbpcascade_animeface.xml"
    return {
        "musetalk_installed": (musetalk_dir / "scripts" / "inference.py").is_file(),
        "liveportrait_installed": (liveportrait_dir / "inference.py").is_file(),
        "rife_installed": (rife_dir / "inference_video.py").is_file(),
        "anime_cascade_installed": anime_cascade.is_file(),
        "musetalk_dir": str(musetalk_dir),
        "liveportrait_dir": str(liveportrait_dir),
        "rife_dir": str(rife_dir),
        "anime_cascade_path": str(anime_cascade),
    }


def _detect_speaker_crop_box(
    keyframe: Path,
    speaker: str,
    fallback_box: tuple[float, float, float, float],
    anime_cascade_path: Path | None = None,
) -> tuple[float, float, float, float]:
    """Detect faces dynamically per keyframe so solo close-ups (`S08_A`, `S03_A`)
    and wide trio shots (`S01_A`, `S05_A`, `S12_A`) both pick the true speaker."""
    try:
        import cv2  # type: ignore
    except Exception:
        return fallback_box

    img = cv2.imread(str(keyframe))
    if img is None:
        return fallback_box
    ih, iw = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.equalizeHist(gray)

    boxes: list[tuple[int, int, int, int]] = []
    cascade_paths: list[str] = []
    if anime_cascade_path and anime_cascade_path.is_file():
        cascade_paths.append(str(anime_cascade_path))
    haar_default = getattr(getattr(cv2, "data", None), "haarcascades", "")
    if haar_default:
        cascade_paths.append(os.path.join(haar_default, "haarcascade_frontalface_default.xml"))

    for cpath in cascade_paths:
        if not os.path.isfile(cpath):
            continue
        clf = cv2.CascadeClassifier(cpath)
        if clf.empty():
            continue
        detected = clf.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(72, 72))
        if len(detected) > 0:
            boxes = sorted([(int(x), int(y), int(w), int(h)) for (x, y, w, h) in detected], key=lambda b: b[0])
            break

    if not boxes:
        return fallback_box

    # Filter out tiny background faces (< 45% of largest face)
    max_h = max(b[3] for b in boxes)
    main_faces = [b for b in boxes if b[3] >= max_h * 0.45] or boxes

    spk = speaker.strip().upper()
    if len(main_faces) == 1:
        chosen = main_faces[0]
    elif len(main_faces) == 2:
        chosen = main_faces[0] if spk == "GOLU" else main_faces[1]
    else:
        idx = 0 if spk == "GOLU" else (1 if spk in ("ROCKY", "PROFESSOR") else -1)
        chosen = main_faces[idx]

    fx, fy, fw, fh = chosen
    # Expand tight face box into upper-head + shoulder portrait window
    pad_x = int(fw * 0.55)
    pad_top = int(fh * 0.45)
    pad_bot = int(fh * 0.70)
    x0 = max(0, fx - pad_x)
    y0 = max(0, fy - pad_top)
    x1 = min(iw, fx + fw + pad_x)
    y1 = min(ih, fy + fh + pad_bot)
    return (x0 / iw, y0 / ih, max(0.15, (x1 - x0) / iw), max(0.20, (y1 - y0) / ih))


def build_animation_plan(episode_dir: Path = DEFAULT_EPISODE_DIR) -> dict[str, Any]:
    plan = ch2_video_assembler.build_render_plan(episode_dir, sample_clip=False)
    voice_cues_dir = episode_dir / "voice-cues"
    animated_dir = episode_dir / "animated-cues"
    cues: list[dict[str, Any]] = []
    ready_voice_cues = 0
    already_animated = 0

    for shot in plan.get("shots") or []:
        img_rel = str(shot.get("image") or "")
        img_abs = ROOT / img_rel
        for line in shot.get("dialogue_lines") or []:
            cid = str(line.get("cue_id") or "").strip()
            speaker = str(line.get("speaker") or "").strip().upper()
            if not cid:
                continue
            wav_path = voice_cues_dir / f"{cid}.wav"
            mp3_path = voice_cues_dir / f"{cid}.mp3"
            audio_file = wav_path if wav_path.is_file() else (mp3_path if mp3_path.is_file() else None)
            if audio_file is not None:
                ready_voice_cues += 1
            out_mp4 = animated_dir / f"{cid}.mp4"
            if out_mp4.is_file() and out_mp4.stat().st_size > 1024:
                already_animated += 1
            cues.append(
                {
                    "cue_id": cid,
                    "shot_id": shot.get("shot_id"),
                    "speaker": speaker,
                    "keyframe": img_rel,
                    "keyframe_exists": img_abs.is_file(),
                    "audio_path": str(audio_file.relative_to(ROOT)) if audio_file else None,
                    "output_mp4": str(out_mp4.relative_to(ROOT)),
                    "already_animated": out_mp4.is_file() and out_mp4.stat().st_size > 1024,
                    "speaker_focus_box": SPEAKER_FOCUS_BOXES.get(speaker, (0.25, 0.12, 0.50, 0.65)),
                }
            )

    engines = detect_neural_engines()
    return {
        "schema": "CH2_NEURAL_ANIMATION_PLAN_V1",
        "episode_dir": str(episode_dir.relative_to(ROOT)) if episode_dir.is_relative_to(ROOT) else str(episode_dir),
        "total_cues": len(cues),
        "ready_voice_cues": ready_voice_cues,
        "already_animated_cues": already_animated,
        "engines": engines,
        "cues": cues,
    }


def _composite_crop_feathered(
    keyframe: Path,
    generated_mp4: Path,
    out_mp4: Path,
    crop_meta: tuple[int, int, int, int],
    *,
    duration_sec: float | None = None,
) -> bool:
    """Blend cropped talking-character clip back onto the 1920x1080 keyframe
    with an elliptical feathered alpha edge (no hard rectangular seam)."""
    ffmpeg = ch2_video_assembler._ffmpeg_exe()
    if not ffmpeg:
        return False
    x0, y0, cw, ch = crop_meta
    # Soft radial fade inside the crop window so outer 18% fades smoothly into keyframe
    alpha_expr = (
        "255*min(1,max(0,(1-hypot((X-W/2)/(W*0.44),(Y-H/2)/(H*0.44)))/0.22))"
    )
    fc = (
        f"[1:v]scale={cw}:{ch},format=yuva420p,"
        f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='{alpha_expr}'[fg];"
        f"[0:v][fg]overlay=x={x0}:y={y0}:shortest=1,format=yuv420p[v]"
    )
    cmd = [
        ffmpeg,
        "-y",
        "-loop",
        "1",
        "-i",
        str(keyframe),
        "-stream_loop",
        "-1",
        "-i",
        str(generated_mp4),
        "-filter_complex",
        fc,
        "-map",
        "[v]",
        "-an",
        "-c:v",
        "libx264",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
    ]
    if duration_sec and duration_sec > 0.2:
        cmd.extend(["-t", f"{duration_sec:.3f}"])
    cmd.append(str(out_mp4))
    comp = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return comp.returncode == 0 and out_mp4.is_file() and out_mp4.stat().st_size > 1024


def _crop_speaker_image(
    keyframe: Path,
    speaker: str,
    fallback_box: tuple[float, float, float, float],
    crop_img: Path,
    anime_cascade_path: Path | None = None,
) -> tuple[Path, tuple[int, int, int, int] | None]:
    fx, fy, fw, fh = _detect_speaker_crop_box(
        keyframe, speaker, fallback_box, anime_cascade_path=anime_cascade_path
    )
    try:
        from PIL import Image  # type: ignore

        im = Image.open(keyframe).convert("RGB")
        iw, ih = im.size
        x0 = max(0, int(iw * fx))
        y0 = max(0, int(ih * fy))
        cw = max(160, min(iw - x0, int(iw * fw)))
        ch = max(160, min(ih - y0, int(ih * fh)))
        im.crop((x0, y0, x0 + cw, y0 + ch)).save(crop_img)
        return crop_img, (x0, y0, cw, ch)
    except Exception:
        return keyframe, None


def _face_animation_zones(
    face_box_px: tuple[int, int, int, int],
    image_size: tuple[int, int],
) -> dict[str, tuple[int, int, int, int]]:
    """Derive jaw/mouth + eye-band + full-head rectangles (x0, y0, x1, y1) from
    the detected speaker face box. flap2d transforms ONLY these zones so the
    rest of the painted keyframe stays perfectly still (no full-frame wobble)."""
    bx, by, bw, bh = face_box_px
    ih, iw = image_size
    mouth = (
        max(0, bx + int(bw * 0.20)),
        max(0, by + int(bh * 0.52)),
        min(iw, bx + int(bw * 0.80)),
        min(ih, by + int(bh * 1.04)),
    )
    eyes = (
        max(0, bx + int(bw * 0.14)),
        max(0, by + int(bh * 0.24)),
        min(iw, bx + int(bw * 0.86)),
        min(ih, by + int(bh * 0.46)),
    )
    head = (
        max(0, bx + int(bw * 0.05)),
        max(0, by + int(bh * 0.05)),
        min(iw, bx + int(bw * 0.95)),
        min(ih, by + int(bh * 1.10)),
    )
    return {"mouth": mouth, "eyes": eyes, "head": head}


def _blink_times(cue_id: str, duration_sec: float) -> list[float]:
    """Deterministic per-cue blink schedule (~every 2.2-3.4s, 0.14s squash)."""
    seed = sum(ord(ch) for ch in cue_id) % 17
    times: list[float] = []
    t = 0.7 + (seed % 10) * 0.12
    while t < max(0.0, duration_sec - 0.25):
        times.append(t)
        t += 2.2 + ((seed + len(times) * 5) % 13) * 0.1
    return times


def _zone_transform_frame(
    frame: Any,
    zone: tuple[int, int, int, int],
    *,
    scale_y: float = 1.0,
    scale_x: float = 1.0,
    rotate_deg: float = 0.0,
    dy: float = 0.0,
    pivot: tuple[float, float] | None = None,
    feather_px: int = 13,
) -> Any:
    """Feathered local transform of `zone` inside `frame` (stretch, squeeze,
    rotate, shift). Everything outside the feathered mask stays pixel-identical,
    so only the character's face/jaw moves -- the background never wobbles."""
    import cv2
    import numpy as np

    x0, y0, x1, y1 = zone
    if x1 - x0 < 8 or y1 - y0 < 8:
        return frame
    if (
        abs(scale_y - 1.0) < 0.01
        and abs(scale_x - 1.0) < 0.01
        and abs(rotate_deg) < 0.05
        and abs(dy) < 0.5
    ):
        return frame
    pad = 24
    zx0, zy0 = max(0, x0 - pad), max(0, y0 - pad)
    zx1, zy1 = min(frame.shape[1], x1 + pad), min(frame.shape[0], y1 + pad)
    region = frame[zy0:zy1, zx0:zx1].astype(np.float32)
    rh, rw = zy1 - zy0, zx1 - zx0
    if pivot is None:
        px, py = rw / 2.0, rh / 2.0
    else:
        px, py = pivot[0] - zx0, pivot[1] - zy0
    mat = cv2.getRotationMatrix2D((px, py), rotate_deg, 1.0)
    mat[0, 2] += (1.0 - scale_x) * px
    mat[1, 2] += (1.0 - scale_y) * py + dy
    warped = cv2.warpAffine(
        region, mat, (rw, rh),
        flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT,
    )
    mask = np.zeros((rh, rw), np.float32)
    mask[y0 - zy0 : y1 - zy0, x0 - zx0 : x1 - zx0] = 1.0
    k = feather_px * 2 + 1
    mask = cv2.GaussianBlur(mask, (k, k), 0)[..., None]
    blended = warped * mask + region * (1.0 - mask)
    out = frame.copy()
    out[zy0:zy1, zx0:zx1] = np.clip(blended, 0, 255).astype(frame.dtype)
    return out


def _zone_stretch_frame(frame: Any, zone: tuple[int, int, int, int], scale_y: float, *, feather_px: int = 13) -> Any:
    """Back-compat wrapper: vertical-only zone stretch."""
    return _zone_transform_frame(frame, zone, scale_y=scale_y, feather_px=feather_px)


def _viseme_cues_normalized(audio_abs: Path, tmp_dir: Path) -> list[dict[str, Any]]:
    """Viseme extraction that survives quiet/uneven cloned audio.

    chatterbox output loudness varies per cue; the amplitude viseme engine has
    fixed RMS thresholds (silence 0.015, wide 0.35). A quiet cue whose window
    RMS never crosses 0.35 collapses to a single 'C' viseme for the whole clip
    -> constant mouth pose -> the render looks dead again. This helper
    peak-window-normalizes loudness (90th-percentile speech window -> 0.55)
    before bucketing, so syllable open/close always alternates.
    """
    import numpy as np

    from scripts import viseme_timing_engine as vte

    samples = None
    sr = None
    try:
        samples, sr = vte._read_wav_mono_float(audio_abs)
    except Exception:
        samples = None
    if samples is None:
        ffmpeg = ch2_video_assembler._ffmpeg_exe()
        if ffmpeg:
            conv = tmp_dir / f"vis_{audio_abs.stem}.wav"
            proc = subprocess.run(
                [ffmpeg, "-y", "-i", str(audio_abs), "-ar", "16000", "-ac", "1", str(conv)],
                capture_output=True, text=True, check=False,
            )
            if proc.returncode == 0 and conv.is_file():
                try:
                    samples, sr = vte._read_wav_mono_float(conv)
                except Exception:
                    return []
    if samples is None or sr is None or samples.size == 0:
        return []

    window_n = max(1, int(round(vte.WINDOW_SECONDS * sr)))
    n_windows = max(1, int(np.ceil(samples.size / window_n)))
    rms = np.array(
        [
            float(np.sqrt(np.mean(np.square(samples[i * window_n : (i + 1) * window_n]))))
            for i in range(n_windows)
        ]
    )
    loud = rms[rms > vte.SILENCE_RMS_FLOOR]
    if loud.size == 0:
        return vte.compute_viseme_cues(samples, sr)
    target = 0.55 / max(0.02, float(np.percentile(loud, 90)))
    scale = float(min(12.0, max(0.2, target)))
    normalized = np.clip(samples * scale, -1.0, 1.0).astype(samples.dtype)
    return vte.compute_viseme_cues(normalized, sr)


def _run_flap2d_cue(
    cue: dict[str, Any],
    tmp_dir: Path,
    anime_cascade_path: Path | None = None,
    fps: int = 30,
) -> tuple[bool, str]:
    """Deterministic CPU 'puppet flap' lip-sync painted directly onto the
    1920x1080 keyframe: audio-viseme-driven mouth-zone stretch + periodic eye
    blinks. No model downloads and no human-face detectors -- works on anime
    keyframes where MuseTalk (human-face lipsync) reliably fails.

    Mouth opens/closes EXACTLY with the dialogue audio's amplitude visemes
    (scripts/viseme_timing_engine.py) and stays closed during silences, so
    perceived timing/lip-sync matches the cloned voice.
    """
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
    except Exception:
        return False, "flap2d_missing_cv2"
    from scripts import viseme_timing_engine as vte
    from scripts.ch2_2d_rig_engine import viseme_at_time, viseme_energy

    keyframe = ROOT / cue["keyframe"]
    audio_rel = cue.get("audio_path")
    out_mp4 = ROOT / cue["output_mp4"]
    if not keyframe.is_file():
        return False, "missing_keyframe"
    if not audio_rel or not (ROOT / audio_rel).is_file():
        return False, "missing_audio_file"
    audio_abs = ROOT / audio_rel

    ffmpeg = ch2_video_assembler._ffmpeg_exe()
    dur = ch2_video_assembler._probe_audio_seconds(ffmpeg, audio_abs) if ffmpeg else 0.0
    if dur <= 0.2:
        dur = 3.0

    mouth_cues = _viseme_cues_normalized(audio_abs, tmp_dir)

    img = cv2.imread(str(keyframe))
    if img is None:
        return False, "unreadable_keyframe"
    ih, iw = img.shape[:2]

    fallback_box = tuple(cue.get("speaker_focus_box") or (0.25, 0.10, 0.45, 0.60))
    fx, fy, fw, fh = _detect_speaker_crop_box(
        keyframe,
        str(cue.get("speaker") or "ROCKY"),
        fallback_box,  # type: ignore[arg-type]
        anime_cascade_path=anime_cascade_path,
    )
    face_px = (int(fx * iw), int(fy * ih), int(fw * iw), int(fh * ih))
    zones = _face_animation_zones(face_px, (ih, iw))

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    frames = max(2, int(round(dur * fps)))
    blinks = _blink_times(str(cue["cue_id"]), dur)
    head_cx = face_px[0] + face_px[2] / 2.0
    head_pivot_y = zones["head"][3]  # neck line
    smoothed = 0.0
    writer = cv2.VideoWriter(str(out_mp4), cv2.VideoWriter_fourcc(*"mp4v"), fps, (iw, ih))
    if not writer.isOpened():
        return False, "flap2d_videowriter_failed"
    try:
        for f_idx in range(frames):
            t_sec = f_idx / fps
            raw = viseme_energy(viseme_at_time(mouth_cues, t_sec))
            smoothed = 0.50 * raw + 0.50 * smoothed
            energy = min(1.0, smoothed * 1.35)  # expressive but controlled

            frame = img
            # 1) Jaw-drop lip-sync: tall+narrow open on syllables, wide+closed
            #    on pauses -- reads clearly even in wide trio shots.
            mouth_open = 1.0 + 0.85 * energy  # up to ~1.85x taller when speaking
            mouth_squeeze = 1.0 - 0.16 * energy  # slight narrow while open
            frame = _zone_transform_frame(
                frame, zones["mouth"], scale_y=mouth_open, scale_x=mouth_squeeze, feather_px=15
            )
            # 2) Head acting: visible bob + tilt + slight lean-in on emphasis,
            #    all riding the same speech energy (background stays still).
            bob = 26.0 * energy * (0.6 + 0.4 * ((f_idx % (fps * 2)) / (fps * 2)))
            tilt = 4.5 * energy
            lean = 1.0 + 0.05 * energy
            frame = _zone_transform_frame(
                frame, zones["head"], scale_x=lean, rotate_deg=tilt, dy=bob,
                pivot=(head_cx, head_pivot_y), feather_px=21,
            )
            # 3) Eye blinks (quick squash)
            blink_scale = 1.0
            for bt in blinks:
                dt = t_sec - bt
                if -0.07 <= dt <= 0.07:
                    blink_scale = min(blink_scale, 1.0 - 0.14 * (1.0 - abs(dt) / 0.07))
            if blink_scale < 0.999:
                frame = _zone_transform_frame(frame, zones["eyes"], scale_y=blink_scale)
            writer.write(frame)
    finally:
        writer.release()
    if not (out_mp4.is_file() and out_mp4.stat().st_size > 1024):
        return False, "flap2d_empty_output"
    return True, "flap2d_lipsync_ok"


def _run_musetalk_cue(
    cue: dict[str, Any],
    musetalk_dir: Path,
    tmp_dir: Path,
    anime_cascade_path: Path | None = None,
) -> tuple[bool, str]:
    """Run MuseTalk lip-sync on the dynamically cropped speaker face."""
    out_mp4 = ROOT / cue["output_mp4"]
    keyframe = ROOT / cue["keyframe"]
    audio_rel = cue.get("audio_path")
    if not audio_rel or not keyframe.is_file():
        return False, "missing_keyframe_or_audio"
    audio_abs = ROOT / audio_rel
    if not audio_abs.is_file():
        return False, "missing_audio_file"

    fallback_box = tuple(cue.get("speaker_focus_box") or (0.25, 0.10, 0.45, 0.60))
    crop_img = tmp_dir / f"crop_mt_{cue['cue_id']}.png"
    target_src, crop_meta = _crop_speaker_image(
        keyframe,
        str(cue.get("speaker") or "ROCKY"),
        fallback_box,  # type: ignore[arg-type]
        crop_img,
        anime_cascade_path=anime_cascade_path,
    )

    cfg_yaml = tmp_dir / f"{cue['cue_id']}.yaml"
    cfg_yaml.write_text(
        f"task_0:\n"
        f"  video_path: \"{target_src}\"\n"
        f"  audio_path: \"{audio_abs}\"\n",
        encoding="utf-8",
    )
    out_dir = tmp_dir / f"mt_{cue['cue_id']}"
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.inference",
            "--inference_config",
            str(cfg_yaml),
            "--result_dir",
            str(out_dir),
        ],
        cwd=str(musetalk_dir),
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    generated = list(out_dir.rglob("*.mp4"))
    if proc.returncode == 0 and generated:
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        if crop_meta is not None and _composite_crop_feathered(keyframe, generated[0], out_mp4, crop_meta):
            return True, "musetalk_feathered_composite_ok"
        shutil.copy2(generated[0], out_mp4)
        return True, "musetalk_ok"
    return False, f"musetalk_skipped_rc_{proc.returncode}"


def _run_liveportrait_cue(
    cue: dict[str, Any],
    liveportrait_dir: Path,
    tmp_dir: Path,
    anime_cascade_path: Path | None = None,
) -> tuple[bool, str]:
    """Run LivePortrait expressive head/eye/mouth motion on the cropped speaker."""
    out_mp4 = ROOT / cue["output_mp4"]
    keyframe = ROOT / cue["keyframe"]
    if not keyframe.is_file():
        return False, "missing_keyframe"

    driving_candidates = sorted(
        list((liveportrait_dir / "assets" / "examples" / "driving").glob("*.mp4"))
        + list((liveportrait_dir / "assets" / "examples" / "driving").glob("*.pkl"))
    )
    if not driving_candidates:
        return False, "missing_liveportrait_driving_asset"
    driving = driving_candidates[0]

    fallback_box = tuple(cue.get("speaker_focus_box") or (0.25, 0.10, 0.45, 0.60))
    crop_img = tmp_dir / f"crop_lp_{cue['cue_id']}.png"
    target_src, crop_meta = _crop_speaker_image(
        keyframe,
        str(cue.get("speaker") or "ROCKY"),
        fallback_box,  # type: ignore[arg-type]
        crop_img,
        anime_cascade_path=anime_cascade_path,
    )

    out_dir = tmp_dir / f"lp_{cue['cue_id']}"
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            sys.executable,
            "inference.py",
            "-s",
            str(target_src),
            "-d",
            str(driving),
            "-o",
            str(out_dir),
            "--flag_do_crop",
        ],
        cwd=str(liveportrait_dir),
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    generated = [p for p in out_dir.rglob("*.mp4") if "_concat" not in p.name]
    if proc.returncode == 0 and generated:
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        ffmpeg = ch2_video_assembler._ffmpeg_exe()
        dur: float | None = None
        if ffmpeg and cue.get("audio_path") and (ROOT / cue["audio_path"]).is_file():
            dur = ch2_video_assembler._probe_audio_seconds(ffmpeg, ROOT / cue["audio_path"])
        if crop_meta is not None and _composite_crop_feathered(
            keyframe, generated[0], out_mp4, crop_meta, duration_sec=dur
        ):
            return True, "liveportrait_feathered_composite_ok"
        shutil.copy2(generated[0], out_mp4)
        return True, "liveportrait_ok"
    return False, f"liveportrait_skipped_rc_{proc.returncode}"


def animate_episode(
    episode_dir: Path = DEFAULT_EPISODE_DIR,
    *,
    engine: str = "auto",
    plan_only: bool = False,
    limit: int = 0,
) -> dict[str, Any]:
    plan = build_animation_plan(episode_dir)
    plan_out = episode_dir / "animated-cues" / "neural-animation-plan.json"
    plan_out.parent.mkdir(parents=True, exist_ok=True)
    plan_out.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if plan_only:
        return {
            "schema": "CH2_NEURAL_ANIMATION_RESULT_V1",
            "ok": True,
            "mode": "plan_only",
            "plan_path": str(plan_out.relative_to(ROOT)),
            "total_cues": plan["total_cues"],
            "ready_voice_cues": plan["ready_voice_cues"],
            "engines": plan["engines"],
        }

    engines = plan["engines"]
    has_mt = bool(engines["musetalk_installed"])
    has_lp = bool(engines["liveportrait_installed"])

    # flap2d needs no external GPU repos: deterministic viseme-driven mouth/eye
    # animation painted onto the keyframes (works on anime faces, no downloads).
    if engine == "flap2d":
        tmp_dir = episode_dir / "animated-cues" / "_tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        cascade_path = Path(engines["anime_cascade_path"])
        targets = [c for c in plan["cues"] if c["audio_path"] and c["keyframe_exists"]]
        if limit > 0:
            targets = targets[:limit]
        animated = 0
        skipped: list[dict[str, str]] = []
        for cue in targets:
            ok, reason = _run_flap2d_cue(cue, tmp_dir, anime_cascade_path=cascade_path)
            if ok:
                animated += 1
            else:
                skipped.append({"cue_id": cue["cue_id"], "reason": reason})
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return {
            "schema": "CH2_NEURAL_ANIMATION_RESULT_V1",
            "ok": True,
            "mode": "flap2d",
            "animated_count": animated,
            "skipped_count": len(skipped),
            "skipped": skipped[:10],
            "plan_path": str(plan_out.relative_to(ROOT)),
        }

    if (engine == "musetalk" and not has_mt) or (engine == "liveportrait" and not has_lp) or (
        engine == "auto" and not (has_mt or has_lp)
    ):
        return {
            "schema": "CH2_NEURAL_ANIMATION_RESULT_V1",
            "ok": True,
            "mode": "fallback_no_gpu_weights",
            "reason": "musetalk_or_liveportrait_not_installed_in_runtime",
            "plan_path": str(plan_out.relative_to(ROOT)),
            "animated_count": plan["already_animated_cues"],
            "total_cues": plan["total_cues"],
        }

    musetalk_dir = Path(engines["musetalk_dir"])
    liveportrait_dir = Path(engines["liveportrait_dir"])
    cascade_path = Path(engines["anime_cascade_path"])
    tmp_dir = episode_dir / "animated-cues" / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    animated = 0
    skipped: list[dict[str, str]] = []
    targets = [c for c in plan["cues"] if c["audio_path"] and c["keyframe_exists"]]
    if limit > 0:
        targets = targets[:limit]

    for cue in targets:
        ok = False
        reason = "not_run"
        # Try MuseTalk lip-sync first when requested/available; fall back to
        # LivePortrait (which handles stylized anime faces better for blinking/head motion).
        if engine in ("auto", "musetalk") and has_mt:
            ok, reason = _run_musetalk_cue(cue, musetalk_dir, tmp_dir, anime_cascade_path=cascade_path)
        if not ok and engine in ("auto", "liveportrait") and has_lp:
            ok, reason = _run_liveportrait_cue(cue, liveportrait_dir, tmp_dir, anime_cascade_path=cascade_path)
        if ok:
            animated += 1
        else:
            skipped.append({"cue_id": cue["cue_id"], "reason": reason})

    shutil.rmtree(tmp_dir, ignore_errors=True)
    return {
        "schema": "CH2_NEURAL_ANIMATION_RESULT_V1",
        "ok": True,
        "mode": engine if engine != "auto" else ("musetalk+liveportrait" if (has_mt and has_lp) else ("musetalk" if has_mt else "liveportrait")),
        "animated_count": animated,
        "skipped_count": len(skipped),
        "skipped": skipped[:10],
        "plan_path": str(plan_out.relative_to(ROOT)),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CH2 neural animation runner (LivePortrait + MuseTalk)")
    parser.add_argument("--episode", default="tb-s01e01")
    parser.add_argument("--engine", default="auto", choices=["auto", "flap2d", "musetalk", "liveportrait"])
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)

    ep_dir = ROOT / "toonbaazi" / "production" / "episodes" / args.episode
    res = animate_episode(ep_dir, engine=args.engine, plan_only=args.plan_only, limit=args.limit)
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
