#!/usr/bin/env python3
"""Render a local, silent, text-only 9:16 preview from supplied scene copy.

Only Pillow and the bundled imageio-ffmpeg binary are used. This helper has
no network access, no asset downloads, and no publishing path. Callers choose
a channel-owned preview directory; the returned artifact is a visual preview,
not evidence of rights clearance or production readiness.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
WIDTH = 720
HEIGHT = 1280
FPS = 12
MIN_SCENES = 6
MAX_SCENES = 40
ALLOWED_OUTPUT_PREFIXES = frozenset({
    "ch3/production/previews",
    "instagram/production/previews",
})


def _safe_output_path(root: Any, relative_path: Any, allowed_prefix: Any) -> Path | None:
    if (
        not isinstance(relative_path, str) or not relative_path.strip()
        or "\\" in relative_path or "\x00" in relative_path
        or not isinstance(allowed_prefix, str)
        or allowed_prefix not in ALLOWED_OUTPUT_PREFIXES
    ):
        return None
    pure = PurePosixPath(relative_path)
    prefix = PurePosixPath(allowed_prefix)
    if pure.is_absolute() or ".." in pure.parts or not pure.parts or not pure.is_relative_to(prefix):
        return None
    if pure.suffix.casefold() != ".mp4":
        return None
    try:
        root = Path(os.path.abspath(Path(root)))
        # Do not canonicalize a symlinked root; that could redirect writes.
        root_resolved = root.resolve(strict=True)
        if root_resolved != root or not root.is_dir():
            return None
        cursor = root
        for part in pure.parts[:-1]:
            cursor = cursor / part
            if cursor.is_symlink():
                return None
        cursor.mkdir(parents=True, exist_ok=True)
        resolved_parent = cursor.resolve(strict=True)
        if not resolved_parent.is_relative_to(root_resolved) or not resolved_parent.is_dir():
            return None
        target = root / Path(*pure.parts)
        if target.is_symlink():
            return None
        if target.exists() and (not target.is_file() or not target.resolve(strict=True).is_relative_to(root_resolved)):
            return None
        return target
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


def _scene_text(scene: Any) -> str | None:
    if not isinstance(scene, dict):
        return None
    value = scene.get("text")
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text or len(text) > 220 or any(ord(char) < 32 for char in text):
        return None
    return text


def _load_font(size: int):
    from PIL import ImageFont

    for name in ("DejaVuSans.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size=size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _wrap_text(draw: Any, text: str, font: Any, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        if draw.textlength(word, font=font) > max_width:
            chunks: list[str] = []
            chunk = ""
            for char in word:
                candidate = chunk + char
                if chunk and draw.textlength(candidate, font=font) > max_width:
                    chunks.append(chunk)
                    chunk = char
                else:
                    chunk = candidate
            if chunk:
                chunks.append(chunk)
        else:
            chunks = [word]

        for index, part in enumerate(chunks):
            separator = " " if index == 0 else ""
            candidate = f"{current}{separator}{part}".strip()
            if current and draw.textlength(candidate, font=font) > max_width:
                lines.append(current)
                current = part
            else:
                current = candidate
    if current:
        lines.append(current)
    return lines


def _fit_text_layout(
    draw: Any,
    text: str,
    max_width: int,
    max_height: int,
    *,
    initial_font_size: int,
    minimum_font_size: int,
    line_height_ratio: float,
    minimum_line_height: int,
) -> tuple[Any, list[str], int]:
    font_size = initial_font_size
    while True:
        font = _load_font(font_size)
        lines = _wrap_text(draw, text, font, max_width)
        line_height = max(minimum_line_height, round(font_size * line_height_ratio))
        if len(lines) * line_height <= max_height or font_size <= minimum_font_size:
            return font, lines, line_height
        font_size = max(minimum_font_size, font_size - 2)


def _layout_scene_text(
    draw: Any,
    text: str,
    max_width: int,
    max_height: int = 530,
) -> tuple[Any, list[str], int]:
    """Fit wrapped scene copy inside the frame's safe text box."""
    return _fit_text_layout(
        draw,
        text,
        max_width,
        max_height,
        initial_font_size=54,
        minimum_font_size=18,
        line_height_ratio=4 / 3,
        minimum_line_height=24,
    )


def _layout_disclosure_text(draw: Any, text: str) -> tuple[Any, list[str], int]:
    """Fit all required AI-disclosure text in the reserved lower safe area."""
    return _fit_text_layout(
        draw,
        text,
        WIDTH - 120,
        110,
        initial_font_size=24,
        minimum_font_size=14,
        line_height_ratio=1.2,
        minimum_line_height=16,
    )


def _frame(scene_text: str, index: int, count: int, brand: str, disclosure: str, frame_index: int):
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (WIDTH, HEIGHT), (15, 19, 39))
    draw = ImageDraw.Draw(image)
    # Original, procedural color blocks only; there are no imported images.
    draw.rectangle((0, 0, WIDTH, HEIGHT // 3), fill=(22, 31, 68))
    draw.rectangle((0, HEIGHT * 2 // 3, WIDTH, HEIGHT), fill=(36, 18, 52))
    drift = (frame_index * 9 + index * 73) % (WIDTH + 260) - 130
    draw.ellipse((drift - 160, 165, drift + 160, 485), fill=(31, 85, 111))
    draw.rounded_rectangle((42, 350, WIDTH - 42, 945), radius=42, fill=(9, 13, 28))

    brand_font = _load_font(28)
    small_font = _load_font(24)
    draw.text((52, 72), brand[:48], font=brand_font, fill=(168, 224, 226))
    draw.text((52, 112), f"{index + 1:02d} / {count:02d}", font=small_font, fill=(191, 198, 223))

    body_font, lines, line_height = _layout_scene_text(draw, scene_text, WIDTH - 144)
    block_height = len(lines) * line_height
    y = 648 - block_height // 2
    for line in lines:
        box = draw.textbbox((0, 0), line, font=body_font)
        x = (WIDTH - (box[2] - box[0])) // 2
        draw.text((x, y), line, font=body_font, fill=(251, 246, 236))
        y += line_height

    draw.rounded_rectangle((42, 1064, WIDTH - 42, 1190), radius=28, fill=(17, 23, 45))
    disclosure_font, disclosure_lines, disclosure_line_height = _layout_disclosure_text(draw, disclosure)
    disclosure_height = len(disclosure_lines) * disclosure_line_height
    disclosure_y = 1064 + (126 - disclosure_height) // 2
    for line in disclosure_lines:
        draw.text((60, disclosure_y), line, font=disclosure_font, fill=(255, 211, 143))
        disclosure_y += disclosure_line_height
    return image


def _sha256(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def render_text_video(
    *,
    root: Path,
    output_relative_path: str,
    allowed_prefix: str,
    scenes: Any,
    brand: str,
    disclosure_text: str,
    seconds_per_scene: int = 2,
) -> dict[str, Any]:
    """Render a silent preview; a successful result is never a publish receipt."""
    if not isinstance(scenes, list) or not MIN_SCENES <= len(scenes) <= MAX_SCENES:
        return {"ok": False, "state": "BLOCKED_SCENE_COUNT", "rendered": False}
    normalized = [_scene_text(scene) for scene in scenes]
    if any(scene is None for scene in normalized):
        return {"ok": False, "state": "BLOCKED_INVALID_SCENE_TEXT", "rendered": False}
    if (
        not isinstance(brand, str) or not brand.strip()
        or not isinstance(disclosure_text, str)
        or not disclosure_text.strip()
        or "ai" not in disclosure_text.casefold()
    ):
        return {"ok": False, "state": "BLOCKED_MISSING_AI_DISCLOSURE", "rendered": False}
    if len(disclosure_text) > 220:
        return {"ok": False, "state": "BLOCKED_INVALID_DISCLOSURE", "rendered": False}
    if isinstance(seconds_per_scene, bool) or not isinstance(seconds_per_scene, int) or not 1 <= seconds_per_scene <= 8:
        return {"ok": False, "state": "BLOCKED_INVALID_SCENE_DURATION", "rendered": False}

    output_path = _safe_output_path(root, output_relative_path, allowed_prefix)
    if output_path is None:
        return {"ok": False, "state": "BLOCKED_UNSAFE_OUTPUT_PATH", "rendered": False}
    if output_path.exists() or output_path.is_symlink():
        return {"ok": False, "state": "BLOCKED_OUTPUT_ALREADY_EXISTS", "rendered": False}
    try:
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        from PIL import Image  # noqa: F401 - dependency check before creating a temp artifact
    except Exception:  # noqa: BLE001 - dependency errors are a safe preflight result
        return {"ok": False, "state": "BLOCKED_RENDER_DEPENDENCY", "rendered": False}

    temporary_path: Path | None = None
    temporary_fd: int | None = None
    try:
        temporary_fd, temporary_name = tempfile.mkstemp(
            prefix=f".{output_path.stem}.", suffix=".partial.mp4", dir=output_path.parent
        )
        temporary_path = Path(temporary_name)
        os.close(temporary_fd)
        temporary_fd = None
        command = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
            "-s:v", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "pipe:0",
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "25",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(temporary_path),
        ]
        with tempfile.TemporaryFile() as error_log:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=error_log)
            try:
                assert process.stdin is not None
                frame_count = seconds_per_scene * FPS
                for scene_index, text in enumerate(normalized):
                    assert text is not None
                    for frame_index in range(frame_count):
                        frame = _frame(text, scene_index, len(normalized), brand, disclosure_text, frame_index)
                        process.stdin.write(frame.tobytes())
                process.stdin.close()
                return_code = process.wait(timeout=300)
            except (BrokenPipeError, OSError, subprocess.TimeoutExpired):
                process.kill()
                process.wait(timeout=10)
                raise
            error_log.seek(0, os.SEEK_END)
            error_size = error_log.tell()
            error_log.seek(max(0, error_size - 1200))
            stderr_tail = error_log.read().decode("utf-8", errors="replace")
        if return_code != 0 or not temporary_path.is_file() or temporary_path.stat().st_size <= 0:
            return {"ok": False, "state": "RENDER_FAILED", "rendered": False, "stderr_tail": stderr_tail}
        os.link(temporary_path, output_path)
        temporary_path.unlink()
    except FileExistsError:
        return {"ok": False, "state": "BLOCKED_OUTPUT_ALREADY_EXISTS", "rendered": False}
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError) as exc:
        return {"ok": False, "state": "RENDER_FAILED", "rendered": False, "reason": type(exc).__name__}
    finally:
        if temporary_fd is not None:
            try:
                os.close(temporary_fd)
            except OSError:
                pass
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    digest = _sha256(output_path)
    if digest is None or not SHA256_RE.fullmatch(digest):
        output_path.unlink(missing_ok=True)
        return {"ok": False, "state": "RENDER_HASH_UNAVAILABLE", "rendered": False}
    return {
        "ok": True,
        "state": "LOCAL_PREVIEW_RENDERED_NOT_QC_OR_RIGHTS_CLEARED",
        "rendered": True,
        "preview_path": output_relative_path,
        "preview_sha256": digest,
        "width": WIDTH,
        "height": HEIGHT,
        "fps": FPS,
        "silent_preview": True,
        "external_network_calls": 0,
        "publishing_performed": False,
    }
