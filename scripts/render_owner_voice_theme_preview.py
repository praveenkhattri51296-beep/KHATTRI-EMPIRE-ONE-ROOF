#!/usr/bin/env python3
"""Render deterministic, offline side-by-side owner-review frames.

These are design proposals only: they do not represent production assets,
voice auditions, voice approvals, rights clearance, or publish authorization.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import textwrap
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOCK = ROOT / "config" / "owner-voice-theme-preferences.json"
DEFAULT_OUTPUT = ROOT / "samples" / "owner-voice-theme-side-by-side.png"

W, H = 1480, 980
PANEL_W, PANEL_H = 456, 760
TOP = 154
LEFT = 32
GAP = 24

FONT_FILES = {
    "serif": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    ),
    "sans": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ),
    "condensed": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    "mono": (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ),
}


def _font(size: int, face: str = "sans") -> ImageFont.FreeTypeFont:
    for candidate in FONT_FILES.get(face, FONT_FILES["sans"]):
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _rgb(value: str) -> tuple[int, int, int]:
    value = str(value).lstrip("#")
    if len(value) != 6:
        raise ValueError(f"expected #RRGGBB color, got {value!r}")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _blend(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(a[i] * (1.0 - t) + b[i] * t) for i in range(3))  # type: ignore[return-value]


def _measure(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> int:
    try:
        return int(draw.textlength(text, font=font))
    except Exception:
        return int(len(text) * getattr(font, "size", 16) * 0.58)


def _wrap_pixels(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    result: list[str] = []
    for paragraph in str(text).split("\n"):
        line = ""
        for word in paragraph.split():
            candidate = f"{line} {word}".strip()
            if line and _measure(draw, candidate, font) > width:
                result.append(line)
                line = word
            else:
                line = candidate
        result.append(line)
    return result or [""]


def _draw_lines(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, ...],
    max_width: int,
    line_gap: int = 5,
    stroke_width: int = 0,
    stroke_fill: tuple[int, ...] = (0, 0, 0),
) -> int:
    x, y = xy
    line_h = int(getattr(font, "size", 18) * 1.16)
    for line in _wrap_pixels(draw, text, font, max_width):
        draw.text(
            (x, y), line, font=font, fill=fill,
            stroke_width=stroke_width, stroke_fill=stroke_fill,
        )
        y += line_h + line_gap
    return y


def _panel_base(top: str, bottom: str, accent: str, height: int = PANEL_H) -> Image.Image:
    top_rgb, bottom_rgb = _rgb(top), _rgb(bottom)
    img = Image.new("RGB", (PANEL_W, height), top_rgb)
    draw = ImageDraw.Draw(img, "RGBA")
    for y in range(height):
        t = y / max(1, height - 1)
        draw.line((0, y, PANEL_W, y), fill=_blend(top_rgb, bottom_rgb, t))
    draw.rounded_rectangle(
        (1, 1, PANEL_W - 2, height - 2),
        radius=22,
        outline=(*_rgb(accent), 160),
        width=2,
    )
    return img


def _badge(draw: ImageDraw.ImageDraw, x: int, y: int, label: str, accent: str, *, width: int | None = None) -> None:
    font = _font(15, "mono")
    actual_w = width or (_measure(draw, label, font) + 26)
    draw.rounded_rectangle(
        (x, y, x + actual_w, y + 32), radius=9,
        fill=(9, 11, 17, 255), outline=(*_rgb(accent), 205), width=1,
    )
    draw.text((x + 12, y + 8), label, font=font, fill=(*_rgb(accent), 255))


def _make_ch1(signature: dict[str, Any]) -> Image.Image:
    palette = signature["palette"]
    img = _panel_base(palette[0], "#101117", palette[2])
    draw = ImageDraw.Draw(img, "RGBA")
    accent = _rgb(palette[2])
    warm = _rgb(palette[3])

    # Noir window-blind shadows and a low, single-source spotlight.
    for idx in range(6):
        y = 120 + idx * 92
        draw.polygon(
            [(0, y), (PANEL_W, y - 66), (PANEL_W, y - 39), (0, y + 28)],
            fill=(0, 0, 0, 47),
        )
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow, "RGBA")
    for ring in range(7, 0, -1):
        r = 38 * ring
        gd.ellipse((117 - r, 313 - r, 117 + r, 313 + r), fill=(*accent, max(5, 19 - ring * 2)))
    img = Image.alpha_composite(img.convert("RGBA"), glow)
    draw = ImageDraw.Draw(img, "RGBA")

    _badge(draw, 24, 22, "CH1  /  DARK PSYCHOLOGY", palette[3], width=286)
    draw.text((24, 69), "NOIR STORY • 01", font=_font(12, "mono"), fill=(233, 226, 213, 205))

    # Abstract, non-identifiable portrait silhouette on the left.
    draw.ellipse((67, 195, 183, 314), fill=(13, 14, 18, 255), outline=(*warm, 138), width=3)
    draw.polygon(
        [(41, 440), (50, 375), (82, 327), (124, 309), (166, 331), (204, 378), (224, 503), (33, 503)],
        fill=(12, 13, 17, 255), outline=(*accent, 155),
    )
    draw.line((130, 337, 130, 500), fill=(*warm, 90), width=2)
    draw.arc((46, 312, 207, 512), 192, 350, fill=(*warm, 170), width=2)

    # Editorial serif headline occupies deliberate right-side negative space.
    draw.text((224, 188), "WHEN YOUR", font=_font(15, "mono"), fill=(*warm, 255))
    _draw_lines(
        draw, (222, 228), "NO IS\nIGNORED", _font(35, "serif"),
        (239, 233, 221, 255), max_width=210, line_gap=8,
        stroke_width=1, stroke_fill=(3, 4, 7, 255),
    )
    draw.line((224, 385, 418, 385), fill=(*accent, 230), width=3)
    draw.text((224, 401), "THE EXIT IS\nTHE ANSWER", font=_font(19, "sans"), fill=(210, 205, 195, 240), spacing=8)

    # Word-highlight captions deliberately sit in the low third.
    draw.rounded_rectangle((24, 567, PANEL_W - 24, 662), radius=12, fill=(5, 6, 10, 225), outline=(*accent, 135), width=1)
    draw.text((42, 584), "THEY EXPECTED YOU TO STAY", font=_font(14, "mono"), fill=(167, 165, 163, 240))
    words = [("YOU", (235, 226, 213, 255)), ("LEFT", (*warm, 255))]
    x = 42
    for word, color in words:
        font = _font(27, "serif")
        draw.text((x, 615), word, font=font, fill=color)
        x += _measure(draw, word, font) + 16
    draw.line((24, 704, PANEL_W - 24, 704), fill=(233, 226, 213, 65), width=1)
    draw.text((25, 721), "MOTION  /  SLOW PUSH → HARD CUT @ 5s", font=_font(12, "mono"), fill=(233, 226, 213, 222))
    draw.text((25, 741), "SERIF HEADLINE • LEFT PORTRAIT • LOW CAPTIONS", font=_font(10, "mono"), fill=(233, 226, 213, 165))
    return img.convert("RGB")


def _make_ch3(signature: dict[str, Any]) -> Image.Image:
    palette = signature["palette"]
    img = _panel_base(palette[0], "#0A1823", palette[2])
    draw = ImageDraw.Draw(img, "RGBA")
    cyan = _rgb(palette[2])
    amber = _rgb(palette[3])

    # Fine research-grid marks and a persistent timeline rail.
    for x in range(22, PANEL_W, 32):
        draw.line((x, 108, x, 694), fill=(61, 143, 152, 20), width=1)
    for y in range(112, 700, 32):
        draw.line((18, y, PANEL_W - 18, y), fill=(61, 143, 152, 20), width=1)
    draw.line((28, 260, 28, 688), fill=(*cyan, 150), width=2)
    for y, stamp in ((281, "T-12"), (434, "T+00"), (602, "T+19")):
        draw.ellipse((20, y - 8, 36, y + 8), fill=(*cyan, 255), outline=(240, 240, 232, 240), width=1)
        draw.text((43, y - 9), stamp, font=_font(11, "mono"), fill=(*cyan, 245))

    _badge(draw, 24, 22, "CH3  /  RESEARCH DESK", palette[2], width=260)
    draw.text((24, 69), "SOURCE-LED • NO UNSOURCED CLAIMS", font=_font(11, "mono"), fill=(242, 240, 232, 205))
    _draw_lines(draw, (25, 119), "WHO MOVED\nTHE SIGNAL?", _font(37, "sans"), (242, 240, 232, 255), 405, line_gap=4)

    # Evidence-board cards: the two columns are intentionally structural, not color-only.
    card_y0, card_y1 = 286, 526
    left_box = (69, card_y0, 238, card_y1)
    right_box = (250, card_y0, 430, card_y1)
    draw.rounded_rectangle(left_box, radius=12, fill=(8, 24, 35, 242), outline=(*cyan, 210), width=2)
    draw.rounded_rectangle(right_box, radius=12, fill=(15, 24, 31, 242), outline=(*amber, 210), width=2)
    draw.text((84, 303), "CLAIM 01", font=_font(12, "mono"), fill=(*cyan, 255))
    _draw_lines(draw, (84, 343), "THE\nTIMESTAMP\nSHIFTED", _font(19, "sans"), (245, 246, 240, 255), 142, line_gap=7)
    draw.text((84, 478), "TESTABLE", font=_font(10, "mono"), fill=(*cyan, 245))
    draw.text((265, 303), "SOURCE A / 10:42Z", font=_font(10, "mono"), fill=(*amber, 255))
    _draw_lines(draw, (265, 343), "2.4s\nLATER", _font(29, "mono"), (245, 246, 240, 255), 148, line_gap=5)
    draw.line((265, 449, 410, 449), fill=(*amber, 140), width=1)
    draw.text((265, 465), "ARCHIVED LOG", font=_font(10, "mono"), fill=(218, 222, 220, 225))
    draw.text((265, 484), "REF  /  SRC-014", font=_font(10, "mono"), fill=(218, 222, 220, 205))

    # Source-to-claim connective arrows and citation-wipe cue.
    draw.line((238, 402, 248, 402), fill=(*amber, 255), width=3)
    draw.polygon([(248, 396), (258, 402), (248, 408)], fill=(*amber, 255))
    draw.rounded_rectangle((70, 555, 430, 657), radius=10, fill=(4, 16, 25, 225), outline=(242, 240, 232, 72), width=1)
    draw.text((88, 573), "EVIDENCE TIMELINE", font=_font(12, "mono"), fill=(242, 240, 232, 235))
    draw.line((91, 615, 399, 615), fill=(*cyan, 170), width=2)
    for x, t in ((99, "ORIGIN"), (244, "EVENT"), (389, "CHECK")):
        draw.ellipse((x - 5, 610, x + 5, 620), fill=(*amber, 255))
        draw.text((x - 29, 628), t, font=_font(9, "mono"), fill=(242, 240, 232, 205))
    draw.line((24, 704, PANEL_W - 24, 704), fill=(242, 240, 232, 65), width=1)
    draw.text((25, 721), "MOTION  /  CARD REVEAL → CITATION WIPE", font=_font(12, "mono"), fill=(242, 240, 232, 222))
    draw.text((25, 741), "MONO SOURCE IDS • CLAIM/EVIDENCE GRID • TIMELINE", font=_font(10, "mono"), fill=(242, 240, 232, 165))
    return img.convert("RGB")


def _make_instagram(signature: dict[str, Any]) -> Image.Image:
    palette = signature["palette"]
    img = _panel_base(palette[0], "#0A0B13", palette[1])
    draw = ImageDraw.Draw(img, "RGBA")
    gold, cyan, violet = _rgb(palette[1]), _rgb(palette[2]), _rgb(palette[3])

    # Platform-safe-zone guides (dotted) keep all key text clear of UI.
    for y in (125, 662):
        for x in range(24, PANEL_W - 24, 14):
            draw.line((x, y, min(x + 6, PANEL_W - 24), y), fill=(*cyan, 85), width=1)
    _badge(draw, 24, 22, "VELOCE DESK  /  9:16", palette[1], width=248)
    draw.text((25, 69), "CYBER-GOLD • FAST RESET CUTS", font=_font(11, "mono"), fill=(245, 235, 211, 215))

    # Split-screen spotlight with typographic hierarchy and three labeled beats.
    card = (28, 157, PANEL_W - 28, 535)
    draw.rounded_rectangle(card, radius=24, fill=(7, 9, 16, 244), outline=(*gold, 230), width=3)
    split_x = 164
    draw.rounded_rectangle((36, 165, split_x, 527), radius=17, fill=(*gold, 30))
    draw.line((split_x, 168, split_x, 524), fill=(*cyan, 160), width=2)
    for i, col in enumerate((gold, cyan, violet)):
        y = 196 + i * 80
        draw.ellipse((73, y, 125, y + 52), outline=(*col, 220), width=3)
        draw.ellipse((88, y + 15, 110, y + 37), fill=(*col, 150))
    draw.text((52, 474), "1.5s", font=_font(20, "mono"), fill=(*gold, 255))

    _badge(draw, 188, 184, "HOOK", palette[1], width=95)
    draw.text((188, 234), "STOP", font=_font(44, "condensed"), fill=(250, 249, 243, 255))
    draw.text((188, 282), "THE", font=_font(44, "condensed"), fill=(250, 249, 243, 255))
    draw.text((188, 330), "SCROLL", font=_font(39, "condensed"), fill=(*gold, 255))
    draw.line((188, 386, 411, 386), fill=(*cyan, 170), width=2)
    draw.text((188, 403), "VALUE  /  01", font=_font(12, "mono"), fill=(*cyan, 250))
    draw.text((188, 429), "One sharp idea.", font=_font(14, "sans"), fill=(230, 233, 240, 230))
    draw.text((188, 452), "SOLUTION  /  CTA", font=_font(11, "mono"), fill=(*violet, 245))
    draw.text((188, 476), "Keep the gold.", font=_font(14, "sans"), fill=(230, 233, 240, 235))

    # Word-synced karaoke line and animated beat markers.
    draw.rounded_rectangle((28, 565, PANEL_W - 28, 642), radius=13, fill=(5, 7, 12, 230), outline=(*cyan, 110), width=1)
    draw.text((45, 579), "WORD SYNC  /", font=_font(11, "mono"), fill=(217, 224, 235, 190))
    draw.text((166, 573), "KEEP", font=_font(23, "condensed"), fill=(230, 233, 240, 215))
    draw.text((240, 573), "THE GOLD", font=_font(23, "condensed"), fill=(*gold, 255))
    draw.text((45, 615), "●  00.0s", font=_font(10, "mono"), fill=(*gold, 255))
    draw.text((174, 615), "●  01.5s RESET", font=_font(10, "mono"), fill=(*cyan, 255))
    draw.text((342, 615), "●  03.0s", font=_font(10, "mono"), fill=(*violet, 255))
    draw.line((24, 704, PANEL_W - 24, 704), fill=(245, 235, 211, 65), width=1)
    draw.text((25, 721), "MOTION  /  PATTERN RESET EVERY 1.5s", font=_font(12, "mono"), fill=(245, 235, 211, 222))
    draw.text((25, 741), "BOLD GEOMETRIC TYPE • SAFE-ZONE CARDS • GLOW", font=_font(10, "mono"), fill=(245, 235, 211, 165))
    return img.convert("RGB")


def render(lock_path: Path = DEFAULT_LOCK, output_path: Path = DEFAULT_OUTPUT) -> dict[str, Any]:
    doc = json.loads(lock_path.read_text(encoding="utf-8"))
    channels = doc.get("channels")
    if not isinstance(channels, dict) or not all(name in channels for name in ("CH1", "CH3", "Instagram")):
        raise ValueError("owner voice/theme config is missing one or more required channels")

    payload = {
        "channels": channels,
        "rejected_voice_ids": doc.get("rejected_voice_ids"),
        "automation_proposal": doc.get("automation_proposal"),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()

    canvas = Image.new("RGB", (W, H), (11, 13, 19))
    draw = ImageDraw.Draw(canvas, "RGBA")
    draw.text((LEFT, 23), "VOICE + VISUAL PREFERENCE LOCK", font=_font(27, "sans"), fill=(245, 245, 240, 255))
    draw.text((LEFT, 62), "OWNER REVIEW  •  PENDING APPROVAL  •  PROPOSAL ONLY / NOT PRODUCTION OUTPUT", font=_font(14, "mono"), fill=(196, 203, 213, 230))
    draw.text((LEFT, 91), f"LOCK DIGEST  {digest[:16]}  •  REJECTED  {', '.join(doc.get('rejected_voice_ids', []))}", font=_font(12, "mono"), fill=(230, 185, 92, 230))

    renderers = {"CH1": _make_ch1, "CH3": _make_ch3, "Instagram": _make_instagram}
    labels = {"CH1": "01  /  NOIR STORYTELLER", "CH3": "02  /  INVESTIGATIVE DESK", "Instagram": "03  /  CYBER-GOLD REELS"}
    for idx, name in enumerate(("CH1", "CH3", "Instagram")):
        x = LEFT + idx * (PANEL_W + GAP)
        y = TOP
        signature = channels[name].get("visual_signature")
        if not isinstance(signature, dict):
            raise ValueError(f"{name} visual_signature is invalid")
        frame = renderers[name](signature)
        canvas.paste(frame, (x, y))
        draw = ImageDraw.Draw(canvas, "RGBA")
        draw.text((x, y - 25), labels[name], font=_font(13, "mono"), fill=(230, 235, 244, 225))

    draw.text((LEFT, 936), "VISUAL PREVIEW ONLY  •  Voice IDs are still unapproved; no casting, healing, or publishing is enabled.", font=_font(13, "mono"), fill=(232, 221, 195, 225))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path, format="PNG", optimize=True)
    return {"ok": True, "path": str(output_path), "sha256": hashlib.sha256(output_path.read_bytes()).hexdigest(), "lock_digest": digest}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    result = render(args.lock, args.out)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
