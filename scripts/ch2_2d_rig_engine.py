#!/usr/bin/env python3
"""CH2 Toonbaazi True 2D Articulated Puppet & Rig Animation Engine (V1).

Replaces static slideshow panning with genuine frame-by-frame 2D rigged
cartoon animation (24/30fps, zero paid APIs, pure Python + Pillow + FFmpeg):
  - Painted cafe backgrounds (BG_CAFE_WIDE_DNA_V2 / BG_CAFE_WIDE) with
    scene-reactive monsoon night lighting, rain streaks, lightning flash,
    swaying hanging lamp, glowing cafe lantern, rising chai steam, digital
    '09:00 NETWORK OFFLINE' board, and overhead ceiling fan.
  - Cel-shaded articulated 2D character rigs (GOLU, ROCKY, KHATTRI, PROFESSOR)
    drawn at 2x SSAA with dark comic ink outlines:
      * Sinusoidal breathing + speech bounce & head tilt/nod
      * Articulated 2-joint arms (hold_phone, palms_up, point, finger_up,
        chin_think, arms_crossed, idle)
      * Natural eye blinking + speaker-tracking pupils + emotional eyebrows
      * Frame-accurate 8-shape phoneme lip-sync (X, A-H) from viseme cues
  - Dynamic multi-angle camera cuts (wide_trio, speaker_closeup, two_shot)
    streamed straight into FFmpeg rawvideo (no slow per-frame disk I/O).

Zero paid APIs, zero publish authority.
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WIDTH = 1920
DEFAULT_HEIGHT = 1080
DEFAULT_FPS = 24

INK = (22, 18, 24, 255)

CHARACTER_SPECS: dict[str, dict[str, Any]] = {
    "GOLU": {
        "skin": (236, 182, 144, 255),
        "skin_shadow": (206, 148, 112, 255),
        "hair": (26, 24, 30, 255),
        "shirt": (38, 142, 146, 255),
        "shirt_shadow": (25, 102, 108, 255),
        "jacket": None,
        "glasses": False,
        "sunglasses_head": False,
        "head_rx": 78,
        "head_ry": 82,
        "torso_w": 230,
        "torso_h": 220,
        "cheek_blush": True,
    },
    "ROCKY": {
        "skin": (224, 166, 124, 255),
        "skin_shadow": (188, 130, 92, 255),
        "hair": (28, 24, 26, 255),
        "shirt": (198, 86, 62, 255),
        "shirt_shadow": (154, 60, 42, 255),
        "jacket": (44, 78, 128, 255),
        "jacket_shadow": (28, 54, 94, 255),
        "glasses": False,
        "sunglasses_head": True,
        "head_rx": 66,
        "head_ry": 78,
        "torso_w": 198,
        "torso_h": 228,
        "cheek_blush": False,
    },
    "KHATTRI": {
        "skin": (218, 160, 118, 255),
        "skin_shadow": (182, 126, 88, 255),
        "hair": (22, 22, 28, 255),
        "shirt": (236, 232, 224, 255),
        "shirt_shadow": (200, 194, 186, 255),
        "jacket": (136, 116, 168, 255),
        "jacket_shadow": (102, 84, 134, 255),
        "glasses": True,
        "sunglasses_head": False,
        "head_rx": 64,
        "head_ry": 76,
        "torso_w": 182,
        "torso_h": 224,
        "cheek_blush": False,
    },
    "PROFESSOR": {
        "skin": (214, 164, 130, 255),
        "skin_shadow": (178, 132, 102, 255),
        "hair": (82, 84, 94, 255),
        "shirt": (235, 235, 240, 255),
        "shirt_shadow": (200, 200, 210, 255),
        "jacket": (64, 68, 84, 255),
        "jacket_shadow": (44, 48, 62, 255),
        "glasses": True,
        "sunglasses_head": False,
        "head_rx": 64,
        "head_ry": 78,
        "torso_w": 184,
        "torso_h": 224,
        "cheek_blush": False,
    },
}


def pick_pose_and_emotion(cue_id: str, speaker: str, dialogue: str) -> tuple[str, str]:
    """Choose expressive acting pose + facial emotion from cue/dialogue."""
    d = dialogue.lower()
    spk = speaker.strip().upper()
    if cue_id == "S01-001":
        return "point", "amused"
    if cue_id == "S01-002" or "?" in d or "maanga" in d or "democracy" in d:
        return "palms_up", "shocked"
    if cue_id == "S01-003" or "naam" in d or "dabana" in d or "09:00" in d:
        return "finger_up", "deadpan"
    if "phone" in d or "signal" in d or "wifi" in d:
        return "hold_phone", "excited"
    if "fan" in d or "ceiling" in d or "upar" in d:
        return "point_up", "deadpan" if spk == "KHATTRI" else ("excited" if spk == "GOLU" else "confused")
    if "bharam" in d or "speed" in d:
        return "arms_crossed", "smug"
    if spk == "KHATTRI":
        return "chin_think", "deadpan"
    if spk == "GOLU":
        return "palms_up", "excited"
    return "point", "smug"


def pick_camera_shot(idx: int, speaker: str, cue_id: str) -> dict[str, Any]:
    """Select dynamic cinema framing: wide trio, close-up speaker, or 2-shot."""
    spk = speaker.strip().upper()
    # Start wide to establish the cafe trio, then cut dynamically to speakers
    if idx == 0 or cue_id.endswith("-001") and idx % 4 == 0:
        return {"mode": "wide_trio", "zoom": 1.02, "focus": "CENTER"}
    if spk in ("GOLU", "ROCKY", "KHATTRI"):
        if idx % 3 == 2:
            return {"mode": "wide_trio", "zoom": 1.06, "focus": spk}
        return {"mode": "closeup", "zoom": 1.62, "focus": spk}
    return {"mode": "wide_trio", "zoom": 1.04, "focus": "CENTER"}


def viseme_at_time(mouth_cues: list[dict[str, Any]], t_sec: float) -> str:
    """Return active phoneme mouth shape ('X', 'A'..'H') at timestamp t_sec."""
    for cue in mouth_cues:
        if float(cue.get("start", 0.0)) <= t_sec < float(cue.get("end", 0.0)):
            return str(cue.get("value") or "X")
    return "X"


def _load_cafe_backdrop(episode_dir: Path, width: int, height: int, scene: str) -> Any:
    from PIL import Image, ImageEnhance, ImageFilter  # type: ignore

    candidates = [
        episode_dir / "generated-concepts" / "BG_CAFE_WIDE_DNA_V2.jpg",
        episode_dir / "generated-concepts" / "BG_CAFE_WIDE.jpg",
        episode_dir / "generated-concepts" / "CHAR_TRIO_V4_OWNER_PICK.png",
    ]
    bg_path = next((p for p in candidates if p.is_file()), None)
    if bg_path is not None:
        img = Image.open(bg_path).convert("RGB")
        # Aspect-fill resize to target resolution
        src_r = img.width / max(1, img.height)
        dst_r = width / max(1, height)
        if src_r > dst_r:
            nh = height
            nw = int(height * src_r)
        else:
            nw = width
            nh = int(width / max(0.1, src_r))
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
        left = max(0, (nw - width) // 2)
        top = max(0, (nh - height) // 2)
        img = img.crop((left, top, left + width, top + height))
        # Soft depth-of-field blur so foreground rigged characters pop cleanly
        img = img.filter(ImageFilter.GaussianBlur(radius=2.2))
        if scene == "S01":
            # Monsoon night blackout mood (deep cool blue-slate grade)
            img = ImageEnhance.Brightness(img).enhance(0.46)
            img = ImageEnhance.Color(img).enhance(0.85)
            tint = Image.new("RGB", (width, height), (14, 24, 46))
            img = Image.blend(img, tint, 0.36)
        else:
            img = ImageEnhance.Brightness(img).enhance(0.68)
            tint = Image.new("RGB", (width, height), (36, 22, 12))
            img = Image.blend(img, tint, 0.14)
        return img.convert("RGBA")

    # Procedural warm cafe backdrop fallback
    base_col = (20, 28, 48, 255) if scene == "S01" else (48, 34, 24, 255)
    return Image.new("RGBA", (width, height), base_col)


def _draw_thick_limb(
    draw: Any,
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    width_px: int,
    fill: tuple[int, int, int, int],
) -> None:
    """Draw a cel-shaded 2-joint articulated arm (shoulder -> elbow -> wrist)."""
    # Outer ink stroke
    draw.line([p0, p1, p2], fill=INK, width=width_px + 8, joint="curve")
    r_out = (width_px + 8) / 2
    for pt in (p0, p1, p2):
        draw.ellipse((pt[0] - r_out, pt[1] - r_out, pt[0] + r_out, pt[1] + r_out), fill=INK)
    # Inner color fill
    draw.line([p0, p1, p2], fill=fill, width=width_px, joint="curve")
    r_in = width_px / 2
    for pt in (p0, p1, p2):
        draw.ellipse((pt[0] - r_in, pt[1] - r_in, pt[0] + r_in, pt[1] + r_in), fill=fill)


def _draw_mouth(
    draw: Any,
    cx: float,
    cy: float,
    mouth_val: str,
    emotion: str,
    scale: float,
) -> None:
    """Draw expressive phoneme-synced cartoon mouth (teeth, tongue, cavity)."""
    s = scale
    v = mouth_val.upper()
    if v == "X":
        if emotion in ("smug", "excited", "amused"):
            draw.arc(
                (cx - 18 * s, cy - 8 * s, cx + 18 * s, cy + 12 * s),
                start=10,
                end=170,
                fill=INK,
                width=max(2, int(4 * s)),
            )
        elif emotion == "shocked":
            draw.ellipse(
                (cx - 10 * s, cy - 8 * s, cx + 10 * s, cy + 12 * s),
                fill=(92, 28, 34, 255),
                outline=INK,
                width=max(2, int(3 * s)),
            )
        else:
            draw.line(
                [(cx - 15 * s, cy + 2 * s), (cx + 15 * s, cy)],
                fill=INK,
                width=max(2, int(4 * s)),
            )
        return

    # Active talking viseme dimensions
    if v in ("D", "E", "H"):
        rx, ry = 22 * s, 18 * s
    elif v in ("F", "G"):
        rx, ry = 12 * s, 14 * s
    elif v == "C":
        rx, ry = 18 * s, 10 * s
    else:  # A, B
        rx, ry = 16 * s, 6 * s

    # Mouth cavity
    box = (cx - rx, cy - ry * 0.65, cx + rx, cy + ry * 1.1)
    draw.chord(box, start=0, end=360, fill=(88, 22, 30, 255), outline=INK, width=max(2, int(3.5 * s)))
    # Tongue inside bottom
    if ry >= 9 * s:
        draw.chord(
            (cx - rx * 0.68, cy + ry * 0.1, cx + rx * 0.68, cy + ry * 1.05),
            start=180,
            end=360,
            fill=(224, 104, 114, 255),
        )
    # Upper teeth strip
    if rx >= 14 * s and ry >= 8 * s:
        draw.rectangle(
            (cx - rx * 0.72, cy - ry * 0.58, cx + rx * 0.72, cy - ry * 0.15),
            fill=(250, 250, 252, 255),
        )
    # Re-stroke clean outline
    draw.ellipse(box, outline=INK, width=max(2, int(3.5 * s)))


def _draw_hair(draw: Any, name: str, hx: float, hy: float, rx: float, ry: float, spec: dict[str, Any]) -> None:
    col = spec["hair"]
    if name == "GOLU":
        # Tousled messy rounded locks
        puffs = [
            (hx - rx * 0.65, hy - ry * 0.52, rx * 0.48),
            (hx - rx * 0.20, hy - ry * 0.78, rx * 0.52),
            (hx + rx * 0.30, hy - ry * 0.72, rx * 0.48),
            (hx + rx * 0.68, hy - ry * 0.42, rx * 0.40),
        ]
        for px, py, pr in puffs:
            draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=col, outline=INK, width=4)
        draw.chord((hx - rx * 1.03, hy - ry * 1.08, hx + rx * 1.03, hy + ry * 0.05), 175, 365, fill=col)
    elif name == "ROCKY":
        # Spiky energetic front swoop + sunglasses perched on hair
        pts = [
            (hx - rx * 1.04, hy - ry * 0.18),
            (hx - rx * 1.08, hy - ry * 0.78),
            (hx - rx * 0.55, hy - ry * 1.24),
            (hx - rx * 0.15, hy - ry * 0.98),
            (hx + rx * 0.22, hy - ry * 1.32),
            (hx + rx * 0.68, hy - ry * 1.04),
            (hx + rx * 1.05, hy - ry * 0.68),
            (hx + rx * 1.02, hy - ry * 0.18),
        ]
        draw.polygon(pts, fill=col, outline=INK, width=4)
        # Sunglasses perched on forehead hair
        for side in (-1, 1):
            gx = hx + side * rx * 0.36
            gy = hy - ry * 0.95
            draw.rounded_rectangle(
                (gx - rx * 0.30, gy - ry * 0.16, gx + rx * 0.30, gy + ry * 0.16),
                radius=10,
                fill=(20, 24, 34, 245),
                outline=(210, 218, 232, 255),
                width=3,
            )
        draw.line([(hx - rx * 0.08, hy - ry * 0.95), (hx + rx * 0.08, hy - ry * 0.95)], fill=(210, 218, 232, 255), width=4)
    else:
        # KHATTRI / PROFESSOR neat layered side-swept hair
        pts = [
            (hx - rx * 1.02, hy - ry * 0.15),
            (hx - rx * 1.02, hy - ry * 0.82),
            (hx - rx * 0.40, hy - ry * 1.18),
            (hx + rx * 0.25, hy - ry * 1.16),
            (hx + rx * 0.88, hy - ry * 0.86),
            (hx + rx * 1.02, hy - ry * 0.15),
            (hx + rx * 0.45, hy - ry * 0.48),
            (hx - rx * 0.25, hy - ry * 0.42),
        ]
        draw.polygon(pts, fill=col, outline=INK, width=4)


def draw_character_rig(
    canvas: Any,
    name: str,
    anchor_x: float,
    anchor_y: float,
    *,
    scale: float = 1.0,
    t_sec: float = 0.0,
    is_speaking: bool = False,
    mouth_val: str = "X",
    pose: str = "idle",
    emotion: str = "neutral",
    gaze_dir: float = 0.0,
    blink_phase: float = 0.0,
) -> None:
    """Draw one cel-shaded articulated 2D character rig onto RGBA canvas."""
    from PIL import Image, ImageDraw  # type: ignore

    spec = CHARACTER_SPECS.get(name, CHARACTER_SPECS["ROCKY"])
    # Render character onto a 2x super-sampled local sprite for crisp anti-aliased ink
    ss = 2
    box_w, box_h = int(460 * scale * ss), int(520 * scale * ss)
    sprite = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(sprite)

    cx = box_w / 2
    base_y = box_h - 12 * scale * ss
    s = scale * ss

    # Procedural breathing & speech energy bounce
    breath = math.sin(t_sec * 2.6 + (0.9 if name == "GOLU" else 0.0))
    talk_bounce = (math.sin(t_sec * 16.0) * 3.5 if (is_speaking and mouth_val != "X") else 0.0) * s
    torso_dy = breath * 3.0 * s - abs(talk_bounce) * 0.5
    head_dy = torso_dy + breath * 2.0 * s - talk_bounce
    head_dx = (math.sin(t_sec * 5.5) * 4.0 if is_speaking else 0.0) * s

    tw = spec["torso_w"] * s
    th = spec["torso_h"] * s
    ty_top = base_y - th + torso_dy

    # --- Torso & Clothing (cel-shaded) ---
    draw.rounded_rectangle(
        (cx - tw * 0.5, ty_top, cx + tw * 0.5, base_y + 24 * s),
        radius=int(48 * s),
        fill=spec["shirt"],
        outline=INK,
        width=int(5 * s),
    )
    # Cel shadow on right side of shirt
    draw.chord(
        (cx + tw * 0.05, ty_top, cx + tw * 0.5, base_y + 20 * s),
        start=270,
        end=90,
        fill=spec["shirt_shadow"],
    )

    if spec.get("jacket"):
        jcol = spec["jacket"]
        jsh = spec["jacket_shadow"]
        # Open jacket/hoodie panels left & right
        for side in (-1, 1):
            x0 = cx - tw * 0.52 if side == -1 else cx + tw * 0.14
            x1 = cx - tw * 0.14 if side == -1 else cx + tw * 0.52
            draw.rounded_rectangle(
                (x0, ty_top - 4 * s, x1, base_y + 24 * s),
                radius=int(24 * s),
                fill=jcol if side == -1 else jsh,
                outline=INK,
                width=int(5 * s),
            )
            # Lapel / collar triangle
            collar = [
                (cx + side * tw * 0.16, ty_top),
                (cx + side * tw * 0.34, ty_top + 48 * s),
                (cx + side * tw * 0.14, ty_top + 66 * s),
            ]
            draw.polygon(collar, fill=jcol, outline=INK, width=int(4 * s))

    # --- Neck ---
    nw, nh = 26 * s, 32 * s
    hx = cx + head_dx
    hy = ty_top - 52 * s + head_dy
    draw.rectangle(
        (cx - nw, ty_top - nh + 8 * s, cx + nw, ty_top + 14 * s),
        fill=spec["skin_shadow"],
        outline=INK,
        width=int(4 * s),
    )

    # --- Ears ---
    rx = spec["head_rx"] * s
    ry = spec["head_ry"] * s
    for side in (-1, 1):
        ex = hx + side * rx * 0.96
        ey = hy + ry * 0.06
        draw.ellipse(
            (ex - 14 * s, ey - 18 * s, ex + 14 * s, ey + 18 * s),
            fill=spec["skin_shadow"],
            outline=INK,
            width=int(4 * s),
        )

    # --- Head (cel shaded) ---
    draw.ellipse(
        (hx - rx, hy - ry, hx + rx, hy + ry),
        fill=spec["skin"],
        outline=INK,
        width=int(5 * s),
    )
    if spec.get("cheek_blush"):
        for side in (-1, 1):
            bx = hx + side * rx * 0.52
            by = hy + ry * 0.25
            draw.ellipse((bx - 16 * s, by - 9 * s, bx + 16 * s, by + 9 * s), fill=(242, 132, 126, 95))

    # --- Eyes & Pupils & Brows ---
    eye_y = hy - ry * 0.08
    eye_dx = rx * 0.38
    ew = 17 * s
    eh = 20 * s if emotion == "shocked" else 16 * s
    is_blink = blink_phase > 0.85

    for side in (-1, 1):
        ex = hx + side * eye_dx
        if is_blink:
            draw.arc(
                (ex - ew, eye_y - 6 * s, ex + ew, eye_y + 10 * s),
                start=10,
                end=170,
                fill=INK,
                width=int(5 * s),
            )
        else:
            # Sclera
            draw.ellipse(
                (ex - ew, eye_y - eh, ex + ew, eye_y + eh),
                fill=(252, 252, 255, 255),
                outline=INK,
                width=int(3.5 * s),
            )
            # Iris/Pupil tracking speaker
            px = ex + gaze_dir * 6 * s
            py = eye_y + (2 * s if pose == "hold_phone" else 0)
            pr = 8.5 * s if emotion != "shocked" else 6.5 * s
            draw.ellipse((px - pr, py - pr, px + pr, py + pr), fill=(32, 26, 30, 255))
            # Crisp anime catchlight dot
            draw.ellipse((px - pr * 0.5, py - pr * 0.55, px - pr * 0.05, py - pr * 0.1), fill=(255, 255, 255, 255))

        # Eyebrow expression
        brow_y = eye_y - eh - (12 * s if emotion in ("shocked", "excited") else 7 * s)
        tilt = (
            -7 * s * side
            if emotion in ("amused", "smug")
            else (6 * s * side if emotion in ("angry", "confused") else 0)
        )
        draw.line(
            [(ex - ew * 1.1, brow_y - tilt), (ex + ew * 1.1, brow_y + tilt)],
            fill=INK,
            width=int(7 * s),
        )

    # --- Nose ---
    draw.arc(
        (hx - 7 * s, hy + ry * 0.08, hx + 8 * s, hy + ry * 0.28),
        start=270,
        end=90,
        fill=INK,
        width=int(3.5 * s),
    )

    # --- Mouth (Phoneme Lip-Sync) ---
    _draw_mouth(draw, hx, hy + ry * 0.52, mouth_val, emotion, s)

    # --- Glasses (Khattri / Professor) ---
    if spec.get("glasses"):
        for side in (-1, 1):
            gx = hx + side * eye_dx
            draw.rounded_rectangle(
                (gx - ew * 1.38, eye_y - eh * 1.18, gx + ew * 1.38, eye_y + eh * 1.18),
                radius=int(8 * s),
                fill=(210, 232, 255, 36),
                outline=(26, 26, 34, 255),
                width=int(4.5 * s),
            )
            # Lens shine
            draw.line(
                [(gx - ew * 0.9, eye_y - eh * 0.7), (gx - ew * 0.2, eye_y + eh * 0.4)],
                fill=(255, 255, 255, 110),
                width=int(3 * s),
            )
        draw.line(
            [(hx - eye_dx + ew * 1.38, eye_y - 2 * s), (hx + eye_dx - ew * 1.38, eye_y - 2 * s)],
            fill=(26, 26, 34, 255),
            width=int(4.5 * s),
        )

    # --- Hair (on top of forehead/glasses rims) ---
    _draw_hair(draw, name, hx, hy, rx, ry, spec)

    # --- Articulated 2-Joint Arms & Hands ---
    arm_col = spec.get("jacket") or spec["shirt"]
    l_sh = (cx - tw * 0.46, ty_top + 24 * s)
    r_sh = (cx + tw * 0.46, ty_top + 24 * s)
    wave = math.sin(t_sec * 7.5) * 10 * s if is_speaking else math.sin(t_sec * 2.2) * 3 * s

    if pose == "hold_phone":
        _draw_thick_limb(draw, l_sh, (cx - tw * 0.55, ty_top + 110 * s), (cx - 26 * s, ty_top + 56 * s), int(26 * s), arm_col)
        _draw_thick_limb(draw, r_sh, (cx + tw * 0.52, ty_top + 110 * s), (cx + 28 * s, ty_top + 58 * s), int(26 * s), arm_col)
        # Glowing smartphone in hands
        px, py = cx, ty_top + 48 * s + wave * 0.3
        draw.rounded_rectangle((px - 22 * s, py - 38 * s, px + 22 * s, py + 38 * s), radius=int(6 * s), fill=(26, 32, 46, 255), outline=INK, width=int(4 * s))
        draw.rounded_rectangle((px - 17 * s, py - 32 * s, px + 17 * s, py + 30 * s), radius=int(4 * s), fill=(110, 224, 255, 255))
        for side in (-1, 1):
            draw.ellipse((px + side * 22 * s - 12 * s, py - 6 * s, px + side * 22 * s + 12 * s, py + 16 * s), fill=spec["skin"], outline=INK, width=int(3.5 * s))
    elif pose == "palms_up":
        l_hand = (cx - tw * 0.66, ty_top + 48 * s + wave)
        r_hand = (cx + tw * 0.66, ty_top + 48 * s - wave * 0.8)
        _draw_thick_limb(draw, l_sh, (cx - tw * 0.72, ty_top + 128 * s), l_hand, int(26 * s), arm_col)
        _draw_thick_limb(draw, r_sh, (cx + tw * 0.72, ty_top + 128 * s), r_hand, int(26 * s), arm_col)
        for hx_pt, hy_pt in (l_hand, r_hand):
            draw.ellipse((hx_pt - 16 * s, hy_pt - 12 * s, hx_pt + 16 * s, hy_pt + 12 * s), fill=spec["skin"], outline=INK, width=int(3.5 * s))
    elif pose == "finger_up":
        _draw_thick_limb(draw, l_sh, (cx - tw * 0.56, ty_top + 135 * s), (cx - tw * 0.25, ty_top + 165 * s), int(25 * s), arm_col)
        r_hand = (cx + tw * 0.44, ty_top + 16 * s + wave * 0.5)
        _draw_thick_limb(draw, r_sh, (cx + tw * 0.64, ty_top + 102 * s), r_hand, int(25 * s), arm_col)
        # Raised index finger
        draw.ellipse((r_hand[0] - 14 * s, r_hand[1] - 12 * s, r_hand[0] + 14 * s, r_hand[1] + 14 * s), fill=spec["skin"], outline=INK, width=int(3.5 * s))
        draw.line([(r_hand[0], r_hand[1] - 10 * s), (r_hand[0], r_hand[1] - 34 * s)], fill=INK, width=int(12 * s))
        draw.line([(r_hand[0], r_hand[1] - 10 * s), (r_hand[0], r_hand[1] - 32 * s)], fill=spec["skin"], width=int(7 * s))
    elif pose in ("point", "point_up"):
        _draw_thick_limb(draw, l_sh, (cx - tw * 0.54, ty_top + 140 * s), (cx - tw * 0.22, ty_top + 170 * s), int(25 * s), arm_col)
        target_y = ty_top + (20 * s if pose == "point_up" else 76 * s) + wave * 0.6
        r_hand = (cx + tw * 0.68, target_y)
        _draw_thick_limb(draw, r_sh, (cx + tw * 0.62, ty_top + 115 * s), r_hand, int(25 * s), arm_col)
        draw.ellipse((r_hand[0] - 14 * s, r_hand[1] - 12 * s, r_hand[0] + 14 * s, r_hand[1] + 12 * s), fill=spec["skin"], outline=INK, width=int(3.5 * s))
    elif pose == "chin_think":
        _draw_thick_limb(draw, l_sh, (cx - tw * 0.54, ty_top + 142 * s), (cx - tw * 0.16, ty_top + 168 * s), int(25 * s), arm_col)
        r_hand = (cx + 18 * s, hy + ry * 0.85)
        _draw_thick_limb(draw, r_sh, (cx + tw * 0.52, ty_top + 105 * s), r_hand, int(25 * s), arm_col)
        draw.ellipse((r_hand[0] - 13 * s, r_hand[1] - 11 * s, r_hand[0] + 13 * s, r_hand[1] + 11 * s), fill=spec["skin"], outline=INK, width=int(3.5 * s))
    else:  # arms_crossed / idle
        _draw_thick_limb(draw, l_sh, (cx - tw * 0.58, ty_top + 132 * s), (cx + tw * 0.15, ty_top + 138 * s), int(25 * s), arm_col)
        _draw_thick_limb(draw, r_sh, (cx + tw * 0.58, ty_top + 132 * s), (cx - tw * 0.15, ty_top + 142 * s), int(25 * s), arm_col)

    # Downsample 2x sprite smoothly onto final frame canvas
    final_sprite = sprite.resize((box_w // ss, box_h // ss), Image.Resampling.BILINEAR)
    paste_x = int(anchor_x - final_sprite.width / 2)
    paste_y = int(anchor_y - final_sprite.height)
    canvas.alpha_composite(final_sprite, (max(0, paste_x), max(0, paste_y)))


def _draw_cafe_foreground_props(
    canvas: Any,
    width: int,
    height: int,
    scene: str,
    t_sec: float,
    shot_id: str,
    cue_id: str,
) -> None:
    """Draw foreground wooden table, glowing lantern, chai glasses, ceiling fan,
    09:00 power board, and atmospheric rain/steam."""
    from PIL import Image, ImageDraw, ImageFont  # type: ignore

    draw = ImageDraw.Draw(canvas, "RGBA")

    # Hanging cafe Edison lamp (gentle pendulum sway)
    sway = math.sin(t_sec * 1.4) * 10
    draw.line([(width * 0.16, 0), (width * 0.16 + sway, height * 0.14)], fill=INK, width=5)
    lx, ly = width * 0.16 + sway, height * 0.15
    draw.ellipse((lx - 64, ly - 48, lx + 64, ly + 64), fill=(255, 200, 95, 48))
    draw.chord((lx - 36, ly - 18, lx + 36, ly + 18), 180, 360, fill=(44, 48, 56, 255), outline=INK, width=4)
    draw.ellipse((lx - 12, ly, lx + 12, ly + 22), fill=(255, 224, 130, 255))

    # Stopped Ceiling Fan gag when S02 mentions ceiling fan
    if scene != "S01":
        fx, fy = width * 0.50, height * 0.07
        draw.line([(fx, 0), (fx, fy)], fill=(62, 58, 54, 255), width=7)
        draw.polygon([(fx - 130, fy - 6), (fx + 130, fy + 6), (fx + 126, fy + 16), (fx - 126, fy + 4)], fill=(78, 72, 66, 255), outline=INK, width=3)
        draw.ellipse((fx - 26, fy - 12, fx + 26, fy + 16), fill=(94, 88, 80, 255), outline=INK, width=3)

    # S01 Monsoon Power Backup / Offline LED Board
    if scene == "S01":
        bx, by = width * 0.72, height * 0.08
        draw.rounded_rectangle((bx, by, bx + 380, by + 165), radius=14, fill=(14, 18, 28, 235), outline=(55, 85, 115, 255), width=4)
        try:
            f_sm = ImageFont.truetype("DejaVuSans-Bold.ttf", 22)
            f_big = ImageFont.truetype("DejaVuSans-Bold.ttf", 58)
        except Exception:
            f_sm = f_big = ImageFont.load_default()
        draw.text((bx + 190, by + 28), "POWER BACKUP", fill=(110, 230, 255, 255), font=f_sm, anchor="mm")
        blink_col = (255, 68, 78, 255) if int(t_sec * 2) % 2 == 0 else (200, 40, 52, 230)
        draw.text((bx + 190, by + 84), "09:00", fill=blink_col, font=f_big, anchor="mm")
        draw.text((bx + 190, by + 138), "NETWORK OFFLINE", fill=(90, 210, 235, 240), font=f_sm, anchor="mm")

    # Wooden Cafe Table at bottom
    table_y = int(height * 0.78)
    draw.rectangle((0, table_y, width, height), fill=(68, 42, 26, 255))
    draw.line([(0, table_y), (width, table_y)], fill=(120, 78, 46, 255), width=8)
    draw.line([(0, table_y + 4), (width, table_y + 4)], fill=INK, width=4)

    # 3 Chai Glasses with rising gentle steam curls
    for gx_frac in (0.30, 0.44, 0.68):
        gx = width * gx_frac
        gy = table_y + 18
        draw.polygon([(gx - 22, gy - 44), (gx + 22, gy - 44), (gx + 16, gy + 16), (gx - 16, gy + 16)], fill=(216, 152, 92, 225), outline=INK, width=3)
        draw.rectangle((gx - 20, gy - 44, gx + 20, gy - 32), fill=(245, 232, 214, 160))
        # Animated steam puff
        st_off = (t_sec * 35) % 28
        draw.arc((gx - 12, gy - 82 - st_off, gx + 6, gy - 50 - st_off), 260, 100, fill=(255, 255, 255, 95), width=3)

    # Warm Table Lantern in center-foreground
    lx2, ly2 = width * 0.55, table_y + 16
    glow_r = 76 + math.sin(t_sec * 9.0) * 8
    draw.ellipse((lx2 - glow_r, ly2 - 58 - glow_r * 0.5, lx2 + glow_r, ly2 + glow_r * 0.4), fill=(255, 175, 65, 55))
    draw.rounded_rectangle((lx2 - 22, ly2 - 64, lx2 + 22, ly2 + 16), radius=6, fill=(255, 200, 90, 230), outline=INK, width=4)
    draw.rectangle((lx2 - 26, ly2 - 74, lx2 + 26, ly2 - 62), fill=(36, 36, 44, 255), outline=INK, width=3)
    draw.rectangle((lx2 - 28, ly2 + 12, lx2 + 28, ly2 + 24), fill=(36, 36, 44, 255), outline=INK, width=3)

    # Comic notification popups for S01-001 ("30 phones / Golu")
    if cue_id == "S01-001":
        try:
            f_pop = ImageFont.truetype("DejaVuSans-Bold.ttf", 20)
        except Exception:
            f_pop = ImageFont.load_default()
        for k, (px, py) in enumerate([(width * 0.18, height * 0.30), (width * 0.34, height * 0.22)]):
            bob = math.sin(t_sec * 6.0 + k * 1.4) * 6
            draw.rounded_rectangle((px, py + bob, px + 145, py + 44 + bob), radius=14, fill=(40, 180, 240, 235), outline=INK, width=3)
            draw.text((px + 72, py + 22 + bob), "Golu x30!", fill=(255, 255, 255, 255), font=f_pop, anchor="mm")

    # Lightning flash on S01-B
    if shot_id == "S01-B" and 0.22 <= (t_sec % 3.5) <= 0.40:
        flash = Image.new("RGBA", (width, height), (225, 240, 255, 85))
        canvas.alpha_composite(flash)


def render_rigged_segment(
    ffmpeg: str,
    episode_dir: Path,
    unit: dict[str, Any],
    aud_wav: Path,
    mouth_cues: list[dict[str, Any]],
    sub_png: Path | None,
    out_seg: Path,
    *,
    unit_idx: int,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    fps: int = DEFAULT_FPS,
    is_first: bool = False,
    is_last: bool = False,
) -> tuple[bool, str]:
    """Stream real 2D rigged animated frames directly into FFmpeg -> MP4 segment."""
    from PIL import Image, ImageDraw  # type: ignore

    dur = float(unit["duration_seconds"])
    frames = max(1, int(round(dur * fps)))
    scene = str(unit.get("scene") or "S01")
    speaker = str(unit.get("speaker") or "ROCKY").strip().upper()
    dialogue = str(unit.get("dialogue") or "")
    cue_id = str(unit.get("cue_id") or "")
    shot_id = str(unit.get("shot_id") or "")

    pose, emotion = pick_pose_and_emotion(cue_id, speaker, dialogue)
    cam = pick_camera_shot(unit_idx, speaker, cue_id)
    backdrop = _load_cafe_backdrop(episode_dir, width, height, scene)
    sub_img = Image.open(sub_png).convert("RGBA") if (sub_png and sub_png.is_file()) else None

    vf_parts = []
    if is_first:
        vf_parts.append("fade=t=in:st=0:d=0.25")
    if is_last:
        vf_parts.append(f"fade=t=out:st={max(0.0, dur - 0.30):.2f}:d=0.30")
    vf_parts.append("format=yuv420p")

    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-vf",
        ",".join(vf_parts),
        "-an",
        "-c:v",
        "libx264",
        "-crf",
        "18",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        str(out_seg),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    # Character stage anchors across 1920x1080 wide frame
    anchors = {
        "GOLU": (width * 0.25, height * 0.85),
        "ROCKY": (width * 0.50, height * 0.84),
        "KHATTRI": (width * 0.75, height * 0.84),
    }

    try:
        for f_idx in range(frames):
            t_sec = f_idx / fps
            frame = backdrop.copy()
            mouth_val = viseme_at_time(mouth_cues, t_sec)

            # Animated monsoon rain streaks in S01
            if scene == "S01":
                rain_draw = ImageDraw.Draw(frame, "RGBA")
                for r_i in range(45):
                    rx = (r_i * 47 - int(t_sec * 160)) % width
                    ry = (r_i * 97 + int(t_sec * 640)) % height
                    rain_draw.line([(rx, ry), (rx - 14, ry + 52)], fill=(195, 222, 255, 58), width=2)

            # Render all 3 characters with live blinking, eye-tracking, and speaker pose
            for cname in ("GOLU", "ROCKY", "KHATTRI"):
                ax, ay = anchors[cname]
                is_spk = cname == speaker
                c_mouth = mouth_val if is_spk else "X"
                c_pose = pose if is_spk else ("hold_phone" if (cue_id == "S01-001" and cname == "GOLU") else "idle")
                c_emo = emotion if is_spk else ("shocked" if cue_id == "S01-002" else "neutral")
                # Non-speakers look toward whoever is talking
                gaze = 0.0
                if not is_spk and speaker in anchors:
                    gaze = 1.0 if anchors[speaker][0] > ax else -1.0
                # Natural staggered eye blinks every ~3.4s
                blink_mod = (t_sec + (0.0 if cname == "GOLU" else (1.1 if cname == "ROCKY" else 2.2))) % 3.4
                blink_phase = 0.92 if blink_mod > 3.25 else 0.0

                draw_character_rig(
                    frame,
                    cname,
                    ax,
                    ay,
                    scale=1.18,
                    t_sec=t_sec,
                    is_speaking=is_spk,
                    mouth_val=c_mouth,
                    pose=c_pose,
                    emotion=c_emo,
                    gaze_dir=gaze,
                    blink_phase=blink_phase,
                )

            _draw_cafe_foreground_props(frame, width, height, scene, t_sec, shot_id, cue_id)

            # Dynamic camera crop/zoom cut (wide trio vs speaker close-up)
            z = float(cam["zoom"]) + (0.04 * (t_sec / max(0.1, dur)))
            if cam["mode"] == "closeup" and cam["focus"] in anchors:
                fx, fy = anchors[cam["focus"]]
                cy_target = fy - height * 0.25
            else:
                fx, cy_target = width * 0.50, height * 0.50

            cw = int(width / z)
            ch = int(height / z)
            x0 = max(0, min(width - cw, int(fx - cw / 2)))
            y0 = max(0, min(height - ch, int(cy_target - ch / 2)))
            if cw < width or ch < height:
                frame = frame.crop((x0, y0, x0 + cw, y0 + ch)).resize(
                    (width, height), Image.Resampling.BILINEAR
                )

            if sub_img is not None:
                frame.alpha_composite(sub_img)

            proc.stdin.write(frame.convert("RGB").tobytes())

        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        rc = proc.wait()
        if rc != 0:
            return False, f"ffmpeg_rig2d_rc_{rc}:{stderr[-250:]}"
        return True, "rig2d_ok"
    except Exception as exc:
        try:
            proc.kill()
        except Exception:
            pass
        return False, f"rig2d_exception:{exc}"
