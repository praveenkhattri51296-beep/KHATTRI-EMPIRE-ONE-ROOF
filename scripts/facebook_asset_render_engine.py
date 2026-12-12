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
from scripts import facebook_crosspost_engine, facebook_quality_gate, viral_caption_seo_framework  # noqa: E402


def _load_sibling(name: str):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().with_name(name))
    if spec is None or spec.loader is None:
        raise ImportError(f"could not load sibling module {name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _measure_encoded_variant(out_path: Path, *, require_luxury: bool) -> dict[str, Any]:
    """Grade the file that would actually be posted, not the manifest about it.

    Every previous Facebook gate in this repo read a JSON document and then
    reported the render as sound. A manifest cannot be too quiet, cannot be a
    single still for twenty seconds, and cannot be a slow push over one image --
    so none of those things could ever fail here. This measures the encoded MP4
    with the same deterministic CH3 media QC (audio loudness, motion, scene
    diversity, distinct pictures, and optionally the measured luxury tier).

    ``ok`` is True only for a real PASS. An unmeasurable file (no ffmpeg, no
    decodable frames) is a failure, never a pass: "could not tell" is exactly
    the video the owner does not want published.
    """
    if not out_path.is_file() or out_path.stat().st_size <= 0:
        return {"ok": False, "reason": "encoded_variant_missing", "failures": ["encoded_variant_missing"]}
    try:
        media_qc = _load_sibling("ch2_render_technical_qc.py")
    except Exception as exc:  # noqa: BLE001 - an unavailable gate is a closed hold
        return {
            "ok": False,
            "reason": "media_qc_module_unavailable",
            "failures": [f"media_qc_module_unavailable:{type(exc).__name__}"],
        }
    report = media_qc.evaluate_channel_media_qc(
        out_path,
        orientation="vertical",
        min_duration_sec=10.0,
        max_duration_sec=180.0,
        min_distinct_pictures=6 if require_luxury else 2,
        require_luxury=require_luxury,
    )
    return report if isinstance(report, dict) else {
        "ok": False,
        "reason": "media_qc_report_invalid",
        "failures": ["media_qc_report_invalid"],
    }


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
    try:
        resolved_root = root.resolve(strict=True)
        cursor = resolved_root
        for part in pure.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                return None
        resolved = cursor.resolve(strict=True)
        if not resolved.is_relative_to(resolved_root) or not resolved.is_file():
            return None
        return resolved
    except (OSError, RuntimeError, ValueError):
        return None


def _safe_output_target(
    root: Path,
    value: Path,
    *,
    allowed_parent: Path,
    suffix: str,
) -> Path | None:
    """Accept only a new, direct-child output under its designated pillar folder."""
    try:
        resolved_root = root.resolve(strict=True)
        requested = Path(value)
        candidate = requested if requested.is_absolute() else resolved_root / requested
        candidate = Path(os.path.abspath(candidate))
        relative = candidate.relative_to(resolved_root)
        expected_parent = Path(allowed_parent)
        if relative.parent != expected_parent or candidate.suffix.casefold() != suffix.casefold():
            return None
        cursor = resolved_root
        for index, part in enumerate(relative.parts):
            cursor = cursor / part
            if cursor.is_symlink():
                return None
            if index < len(relative.parts) - 1 and cursor.exists() and not cursor.is_dir():
                return None
        if candidate.exists() or candidate.is_symlink():
            return None
        return candidate
    except (OSError, RuntimeError, TypeError, ValueError):
        return None


def _ffmpeg_exe() -> str | None:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _load_fb_font(size: int):
    from PIL import ImageFont

    for candidate in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.isfile(candidate):
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _write_brand_overlay(path: Path) -> None:
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    font = _load_fb_font(42)
    # Premium, restrained amber/coral channel mark; no extra slogan, watermark,
    # AI label, or cultural motif is rendered over the CH2 source.
    draw.rounded_rectangle((28, 28, 1052, 150), radius=30, fill=(34, 28, 26, 220), outline=(235, 190, 116, 220), width=2)
    draw.text((66, 67), "TOONBAAZI", font=font, fill=(255, 245, 220, 255))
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
        os.link(tmp_name, path)
        os.unlink(tmp_name)
    finally:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass


def render_facebook_variant(
    *,
    root: Path = ROOT,
    output_path: Path | None = None,
    require_luxury: bool = True,
) -> dict[str, Any]:
    root = Path(root).resolve()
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
    if not isinstance(source, dict) or source.get("source_channel") != "CH2" or source.get("episode") != "tb-s01e01":
        return {"ok": False, "state": "BLOCKED_UNSUPPORTED_CH2_SOURCE", "rendered": False}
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
    try:
        if captions_srt.stat().st_size > 5 * 1024 * 1024:
            raise ValueError("captions file exceeds visual gate limit")
        captions_srt_text = captions_srt.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError, ValueError):
        return {"ok": False, "state": "BLOCKED_CAPTION_TEXT_UNREADABLE", "rendered": False}
    visual_text_gate = facebook_quality_gate.evaluate_visible_text(
        {"watermark_text": "TOONBAAZI"},
        captions_srt_text=captions_srt_text,
    )
    if visual_text_gate.get("ok") is not True:
        return {
            "ok": False,
            "state": "BLOCKED_VISUAL_TEXT_GATE",
            "rendered": False,
            "visual_text_gate": visual_text_gate,
            "publishing_performed": False,
        }

    requested_output = Path(output_path) if output_path is not None else (
        root / VARIANTS_DIR_REL / f"{source['episode']}-facebook-native.mp4"
    )
    out_path = _safe_output_target(
        root,
        requested_output,
        allowed_parent=VARIANTS_DIR_REL,
        suffix=".mp4",
    )
    variant_rel = VARIANTS_DIR_REL / f"{source['episode']}-facebook-native.json"
    variant_path = _safe_output_target(
        root,
        root / variant_rel,
        allowed_parent=VARIANTS_DIR_REL,
        suffix=".json",
    )
    first_post_path = _safe_output_target(
        root,
        root / FIRST_POST_MANIFEST_REL,
        allowed_parent=FIRST_POST_MANIFEST_REL.parent,
        suffix=".json",
    )
    if out_path is None or variant_path is None or first_post_path is None:
        return {
            "ok": False,
            "state": "BLOCKED_UNSAFE_OR_EXISTING_OUTPUT_PATH",
            "rendered": False,
            "publishing_performed": False,
        }

    ffmpeg = _ffmpeg_exe()
    if not ffmpeg:
        return {"ok": False, "state": "BLOCKED_RENDER_DEPENDENCY", "reason": "imageio-ffmpeg is unavailable", "rendered": False}

    out_path.parent.mkdir(parents=True, exist_ok=True)
    first_post_path.parent.mkdir(parents=True, exist_ok=True)
    if (
        _safe_output_target(root, out_path, allowed_parent=VARIANTS_DIR_REL, suffix=".mp4") is None
        or _safe_output_target(root, variant_path, allowed_parent=VARIANTS_DIR_REL, suffix=".json") is None
        or _safe_output_target(
            root, first_post_path,
            allowed_parent=FIRST_POST_MANIFEST_REL.parent,
            suffix=".json",
        ) is None
    ):
        return {
            "ok": False,
            "state": "BLOCKED_UNSAFE_OR_EXISTING_OUTPUT_PATH",
            "rendered": False,
            "publishing_performed": False,
        }
    temp_output = out_path.with_name(f".{out_path.stem}.{uuid.uuid4().hex}.partial.mp4")
    output_created = False
    try:
        with tempfile.TemporaryDirectory(prefix="fb-overlay-", dir=out_path.parent) as tmp_dir:
            overlay_path = Path(tmp_dir) / "facebook-branding.png"
            _write_brand_overlay(overlay_path)
            subtitles_filter = (
                f"subtitles=filename='{_escape_filter_path(captions_srt)}':"
                "force_style='FontName=DejaVu Sans,FontSize=30,Outline=3,Shadow=1,"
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
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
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
        os.link(temp_output, out_path)
        output_created = True
        temp_output.unlink()
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        try:
            temp_output.unlink()
        except OSError:
            pass
        if output_created:
            try:
                out_path.unlink()
            except OSError:
                pass
        return {"ok": False, "state": "RENDER_FAILED", "rendered": False, "reason": type(exc).__name__}

    rendered_hash = _sha256(out_path)
    if rendered_hash is None:
        out_path.unlink(missing_ok=True)
        return {"ok": False, "state": "RENDER_HASH_UNAVAILABLE", "rendered": False}
    if rendered_hash == source_hash:
        out_path.unlink(missing_ok=True)
        return {"ok": False, "state": "REJECTED_IDENTICAL_OUTPUT", "rendered": False}

    source_page_post_text = str(source.get("facebook_post_text") or "")
    # Keep any Facebook-native first-line suggestion outside the exact CH2 copy.
    copy_recommendation = viral_caption_seo_framework.build_facebook_post_recommendation(source_page_post_text)
    caption_seo = viral_caption_seo_framework.build_caption_seo(
        "Facebook",
        hook=source_page_post_text,
        body=source_page_post_text,
        caption=source_page_post_text,
        source_channel="CH2",
    )
    post_id = f"FB-{source['episode']}-NATIVE"
    manifest = {
        "schema": "FACEBOOK_NATIVE_VARIANT_V1",
        "post_id": post_id,
        "generated_by": "facebook_asset_render_engine_v2_caption_seo",
        "draft_placeholder": False,
        "source_channel": "CH2",
        "source_rights_cleared": True,
        "source_qc_state": "pass",
        "source_release_path": source["source_release_path"],
        "source_release_sha256": source["source_release_sha256"],
        "source_video_path": source["source_video_path"],
        "source_video_sha256": source_hash,
        "rendered_video_path": str(out_path.resolve().relative_to(root.resolve())).replace("\\", "/"),
        "rendered_video_sha256": rendered_hash,
        "captions_srt_path": source["captions_srt_path"],
        "captions_srt_sha256": captions_hash,
        "visual_text_gate": visual_text_gate,
        "presentation_profile": PROFILE,
        "presentation_differs_from_source": True,
        "edits_applied": list(REQUIRED_EDITS),
        "captions_attached": True,
        "watermark_text": "TOONBAAZI",
        "page_post_text": source_page_post_text,
        "facebook_copy_recommendation": copy_recommendation,
        "caption_seo": caption_seo,
        "caption_seo_state": "SEO_RECOMMENDATION_ONLY_RELEASE_COPY_PRESERVED",
        # Premium gate binding (owner rule: 100/100 or it does not advance).
        # The local variant inherits the upstream pipeline's premium grade;
        # an ungraded source honestly fails the gate here (fail-closed).
        "page_post_hook": copy_recommendation.get("hook"),
        "muted_hook": copy_recommendation.get("hook"),
        "premium_score": source.get("premium_score"),
        "premium_graded": (
            source.get("premium_graded") is True
            and type(source.get("premium_score")) is int
            and source.get("premium_score") == 100
        ),
    }
    qc = facebook_quality_gate.evaluate_asset(manifest)
    if not qc.get("ok"):
        out_path.unlink(missing_ok=True)
        return {"ok": False, "state": "QUALITY_GATE_REJECTED", "rendered": False, "qc": qc}

    # The manifest gate above judges the paperwork. This one measures the encoded
    # file: audio loudness, motion, scene diversity, distinct pictures, and the
    # luxury tier. A flat, quiet, or single-picture cut deletes here instead of
    # reaching the Page queue.
    media_qc = _measure_encoded_variant(out_path, require_luxury=require_luxury)
    if media_qc.get("ok") is not True:
        out_path.unlink(missing_ok=True)
        return {
            "ok": False,
            "state": "MEDIA_QC_REJECTED",
            "rendered": False,
            "media_qc": media_qc,
            "failures": list(media_qc.get("failures") or []),
            "publishing_performed": False,
        }
    manifest["media_qc_state"] = "PASS_ENCODED_FILE_MEASURED"
    manifest["media_qc"] = {
        "ok": True,
        "verdict": media_qc.get("verdict"),
        "luxury_tier": (media_qc.get("luxury") or {}).get("tier"),
        "audio_stats": media_qc.get("audio_stats"),
        "picture_variety": media_qc.get("picture_variety"),
        "failures": [],
    }

    first_post_manifest = {
        "schema": "FACEBOOK_FIRST_POST_MANIFEST_V1",
        "post_id": post_id,
        "produced_by": "facebook_asset_render_engine_v1",
        "qc_state": "pass",
        "video_path": manifest["rendered_video_path"],
        "video_sha256": rendered_hash,
        "source_channel": "CH2",
        "source_video_sha256": source_hash,
        "source_release_path": source["source_release_path"],
        "source_release_sha256": source["source_release_sha256"],
        "variant_manifest_path": str(variant_rel).replace("\\", "/"),
        "presentation_profile": PROFILE,
        "edits_applied": list(REQUIRED_EDITS),
    }
    created_manifests: list[Path] = []
    try:
        _atomic_write_json(variant_path, manifest)
        created_manifests.append(variant_path)
        _atomic_write_json(first_post_path, first_post_manifest)
        created_manifests.append(first_post_path)
    except (OSError, TypeError, ValueError) as exc:
        for path in created_manifests:
            try:
                path.unlink()
            except OSError:
                pass
        try:
            out_path.unlink()
        except OSError:
            pass
        return {
            "ok": False,
            "state": "MANIFEST_WRITE_FAILED",
            "rendered": False,
            "reason": type(exc).__name__,
            "publishing_performed": False,
        }
    return {
        "ok": True,
        "state": "RENDERED_LOCAL_NOT_POSTED",
        "rendered": True,
        "video_path": manifest["rendered_video_path"],
        "variant_manifest_path": str(variant_rel).replace("\\", "/"),
        "video_sha256": rendered_hash,
        "qc": qc,
        "media_qc": manifest["media_qc"],
        "external_network_calls": 0,
        "publishing_performed": False,
    }


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    require_luxury = "--no-require-luxury" not in argv
    argv = [a for a in argv if a != "--no-require-luxury"]
    output = Path(argv[0]) if argv and not argv[0].startswith("-") else None
    report = render_facebook_variant(output_path=output, require_luxury=require_luxury)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
