#!/usr/bin/env python3
"""Render a CH2 clip into a distinct Facebook-native vertical variant.

The source is accepted only through facebook_crosspost_engine's independent
CH2 review + exact-rights + hash-bound release checks. The renderer then
reframes to 9:16, burns the source's verified subtitle file and adds a
Facebook-specific Toonbaazi frame overlay. It never edits the CH2 source and
never makes a network call.

A render is only written to a variant manifest after the file exists, has a
new SHA-256, and passes facebook_quality_gate. This is a native edit stage,
not a claim that the result is studio-grade or authorized for external
posting. Posting remains local-queue-only until a Meta API adapter is built
and separately owner-authorized.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CHANNEL = "Facebook"
PROFILE = "FACEBOOK_NATIVE_CUT_V1"
REQUIRED_EDITS = [
    "vertical_safe_reframe",
    "burned_in_native_captions",
    "facebook_branding_overlay",
]
VARIANTS_DIR_REL = Path("facebook/production/variants")
FIRST_POST_MANIFEST_REL = Path("facebook/production/first-post-manifest.json")
sys.path.insert(0, str(ROOT))
from scripts import facebook_crosspost_engine, facebook_quality_gate  # noqa: E402


def _load_sibling(name: str):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().with_name(name))
    if spec is None or spec.loader is None:
        raise ImportError(f"could not load sibling module {name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sha256(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _safe_file(root: Path, rel: Any) -> Path | None:
    if not isinstance(rel, str) or not rel.strip():
        return None
    pure = PurePosixPath(rel)
    if pure.is_absolute() or ".." in pure.parts or "\\" in rel:
        return None
    candidate = root / Path(*pure.parts)
    try:
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(root.resolve()) or not resolved.is_file() or candidate.is_symlink():
            return None
        return resolved
    except (OSError, RuntimeError):
        return None


def _ffmpeg_exe() -> str | None:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _write_brand_overlay(path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()
    # Facebook-specific warm amber/coral bands intentionally differ from
    # CH2's source frame; captions are separately burned from the verified SRT.
    draw.rounded_rectangle((34, 34, 1046, 154), radius=30, fill=(108, 52, 22, 230))
    draw.text((68, 68), "TOONBAAZI  /  FACEBOOK CUT", font=font, fill=(255, 245, 220, 255))
    draw.rounded_rectangle((34, 1760, 1046, 1886), radius=28, fill=(31, 25, 23, 220))
    draw.text((68, 1804), "Hinglish animation  •  Sound-off captions", font=font, fill=(255, 234, 197, 255))
    image.save(path, format="PNG", optimize=True)


def _escape_filter_path(path: Path) -> str:
    value = path.resolve().as_posix()
    return value.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def _atomic_write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass


def render_facebook_variant(
    *, root: Path = ROOT, output_path: Path | None = None
) -> dict[str, Any]:
    root = Path(root)
    eligible = facebook_crosspost_engine.eligible_source_assets(root)
    if not eligible:
        return {
            "ok": False,
            "state": "BLOCKED_NO_VERIFIED_CH2_SOURCE",
            "reason": "No source passed CH2 exact-rights, all-review-checks and hash-bound release validation.",
            "rendered": False,
            "publishing_performed": False,
        }
    source = eligible[0]
    source_video = _safe_file(root, source.get("source_video_path"))
    captions_srt = _safe_file(root, source.get("captions_srt_path"))
    if source_video is None or captions_srt is None:
        return {"ok": False, "state": "BLOCKED_UNSAFE_SOURCE_PATH", "rendered": False}
    source_hash = _sha256(source_video)
    captions_hash = _sha256(captions_srt)
    if (
        source_hash is None or captions_hash is None
        or source_hash != source.get("source_video_sha256")
        or captions_hash != source.get("captions_srt_sha256")
    ):
        return {"ok": False, "state": "BLOCKED_SOURCE_HASH_MISMATCH", "rendered": False}

    out_path = Path(output_path) if output_path is not None else (
        root / VARIANTS_DIR_REL / f"{source['episode']}-facebook-native.mp4"
    )
    if not out_path.is_absolute():
        out_path = root / out_path
    try:
        resolved_root = root.resolve()
        out_parent = out_path.parent.resolve()
        if not out_parent.is_relative_to(resolved_root) or out_path.resolve(strict=False) == source_video:
            return {"ok": False, "state": "BLOCKED_UNSAFE_OUTPUT_PATH", "rendered": False}
    except (OSError, RuntimeError):
        return {"ok": False, "state": "BLOCKED_UNSAFE_OUTPUT_PATH", "rendered": False}

    ffmpeg = _ffmpeg_exe()
    if not ffmpeg:
        return {"ok": False, "state": "BLOCKED_RENDER_DEPENDENCY", "reason": "imageio-ffmpeg is unavailable", "rendered": False}

    out_path.parent.mkdir(parents=True, exist_ok=True)
    temp_output = out_path.with_name(f".{out_path.stem}.{uuid.uuid4().hex}.partial.mp4")
    try:
        with tempfile.TemporaryDirectory(prefix="fb-overlay-", dir=out_path.parent) as tmp_dir:
            overlay_path = Path(tmp_dir) / "facebook-branding.png"
            _write_brand_overlay(overlay_path)
            subtitles_filter = (
                f"subtitles=filename='{_escape_filter_path(captions_srt)}':"
                "force_style='FontName=Arial,FontSize=28,Outline=3,Shadow=1,"
                "BorderStyle=1,Alignment=2,MarginV=230,PrimaryColour=&H00FFFFFF,"
                "OutlineColour=&H00000000,BackColour=&H80000000'"
            )
            filter_complex = (
                "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,setsar=1[base];"
                "[1:v]format=rgba[brand];"
                f"[base][brand]overlay=0:0:shortest=1[branded];[branded]{subtitles_filter}[vout]"
            )
            command = [
                ffmpeg, "-hide_banner", "-y", "-i", str(source_video),
                "-loop", "1", "-i", str(overlay_path),
                "-filter_complex", filter_complex,
                "-map", "[vout]", "-map", "0:a?",
                "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", "-shortest", str(temp_output),
            ]
            result = subprocess.run(command, capture_output=True, text=True, timeout=900, check=False)
            if result.returncode != 0 or not temp_output.is_file() or temp_output.stat().st_size <= 0:
                temp_output.unlink(missing_ok=True)
                return {
                    "ok": False,
                    "state": "RENDER_FAILED",
                    "rendered": False,
                    "stderr_tail": (result.stderr or "")[-1200:],
                }
        os.replace(temp_output, out_path)
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        try:
            temp_output.unlink()
        except FileNotFoundError:
            pass
        return {"ok": False, "state": "RENDER_FAILED", "rendered": False, "reason": type(exc).__name__}

    rendered_hash = _sha256(out_path)
    if rendered_hash is None:
        out_path.unlink(missing_ok=True)
        return {"ok": False, "state": "RENDER_HASH_UNAVAILABLE", "rendered": False}
    if rendered_hash == source_hash:
        out_path.unlink(missing_ok=True)
        return {"ok": False, "state": "REJECTED_IDENTICAL_OUTPUT", "rendered": False}

    post_id = f"FB-{source['episode']}-NATIVE"
    manifest = {
        "schema": "FACEBOOK_NATIVE_VARIANT_V1",
        "post_id": post_id,
        "generated_by": "facebook_asset_render_engine_v1",
        "draft_placeholder": False,
        "source_channel": "CH2",
        "source_rights_cleared": True,
        "source_qc_state": "pass",
        "source_release_path": source["source_release_path"],
        "source_video_path": source["source_video_path"],
        "source_video_sha256": source_hash,
        "rendered_video_path": str(out_path.resolve().relative_to(root.resolve())).replace("\\", "/"),
        "rendered_video_sha256": rendered_hash,
        "captions_srt_path": source["captions_srt_path"],
        "captions_srt_sha256": captions_hash,
        "presentation_profile": PROFILE,
        "presentation_differs_from_source": True,
        "edits_applied": list(REQUIRED_EDITS),
        "captions_attached": True,
        "page_post_text": source["facebook_post_text"],
    }
    qc = facebook_quality_gate.evaluate_asset(manifest)
    if not qc.get("ok"):
        out_path.unlink(missing_ok=True)
        return {"ok": False, "state": "QUALITY_GATE_REJECTED", "rendered": False, "qc": qc}

    variant_rel = VARIANTS_DIR_REL / f"{source['episode']}-facebook-native.json"
    variant_path = root / variant_rel
    _atomic_write_json(variant_path, manifest)
    first_post_path = root / FIRST_POST_MANIFEST_REL
    _atomic_write_json(first_post_path, {
        "schema": "FACEBOOK_FIRST_POST_MANIFEST_V1",
        "post_id": post_id,
        "produced_by": "facebook_asset_render_engine_v1",
        "qc_state": "pass",
        "video_path": manifest["rendered_video_path"],
        "video_sha256": rendered_hash,
        "source_channel": "CH2",
        "source_video_sha256": source_hash,
        "source_release_path": source["source_release_path"],
        "variant_manifest_path": str(variant_rel).replace("\\", "/"),
        "presentation_profile": PROFILE,
        "edits_applied": list(REQUIRED_EDITS),
    })
    return {
        "ok": True,
        "state": "RENDERED_LOCAL_NOT_POSTED",
        "rendered": True,
        "video_path": manifest["rendered_video_path"],
        "variant_manifest_path": str(variant_rel).replace("\\", "/"),
        "video_sha256": rendered_hash,
        "qc": qc,
        "external_network_calls": 0,
        "publishing_performed": False,
    }


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    output = Path(argv[0]) if argv else None
    report = render_facebook_variant(output_path=output)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
