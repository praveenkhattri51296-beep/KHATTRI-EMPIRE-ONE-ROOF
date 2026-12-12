"""Real, temporary Facebook-native render smoke test.

This test uses only synthetic local media, patches the source eligibility
provider, and writes under pytest's temporary directory. It never touches the
real Toonbaazi source or Facebook production tree, calls a network API, or
posts content. The separate unit tests cover the release/rights gates.

Two things are proven here that the old version of this file got backwards:

* a real, edited, audio-bearing 16s source renders into a variant that passes
  the *measured* media QC and reaches the LUXURY tier; and
* a flat one-second single-picture source -- which the previous fixtures
  asserted was a valid publishable variant -- is refused and deleted.
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("PIL")
imageio_ffmpeg = pytest.importorskip("imageio_ffmpeg")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import facebook_asset_render_engine as renderer  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ffmpeg() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def _source(root: Path, video: Path, *, page_text: str) -> dict:
    episode = root / "toonbaazi/production/episodes/tb-s01e01"
    episode.mkdir(parents=True, exist_ok=True)
    captions = episode / "synthetic.srt"
    captions.write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nSynthetic source caption\n",
        encoding="utf-8",
    )
    release = episode / "facebook-source-release.json"
    release.write_text("{}", encoding="utf-8")
    return {
        "source_channel": "CH2",
        "episode": "tb-s01e01",
        "source_video_path": video.relative_to(root).as_posix(),
        "source_video_sha256": _sha256(video),
        "captions_srt_path": captions.relative_to(root).as_posix(),
        "captions_srt_sha256": _sha256(captions),
        "source_release_path": "toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json",
        "source_release_sha256": _sha256(release),
        "facebook_post_text": page_text,
        "page_post_hook": "Pehle 3 second me hi twist reveal hota hai.",
        "premium_score": 100,
        "premium_graded": True,
    }


def _flat_source(root: Path) -> Path:
    """One flat colour, one second: the video this gate exists to stop."""
    episode = root / "toonbaazi/production/episodes/tb-s01e01"
    episode.mkdir(parents=True, exist_ok=True)
    video = episode / "flat.mp4"
    result = subprocess.run(
        [
            _ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
            "-i", "color=c=navy:s=320x240:r=12:d=1", "-an", "-c:v", "libx264",
            "-pix_fmt", "yuv420p", str(video),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip("imageio-ffmpeg build cannot create the small synthetic H.264 source")
    return video


def _graded_edited_source(root: Path) -> Path:
    """Eight distinct graded compositions with audio, 16s: a real edit."""
    episode = root / "toonbaazi/production/episodes/tb-s01e01"
    episode.mkdir(parents=True, exist_ok=True)
    pieces: list[Path] = []
    # Eight genuinely different compositions. An earlier version of this fixture
    # shifted one white box 20px per shot over an identical gradient, and the
    # 8x8 silhouette that identifies "which picture is on screen" could not tell
    # those shots apart -- it counted 2 where the dense luxury sweep counted 24.
    # That is a fixture that looks like a wallpaper, not a real edit, so every
    # shot below changes direction, tone, and the shape on screen.
    ramps = [
        ("20+200*(Y/H)", "30+160*(Y/H)", "60+120*(X/W)"),
        ("220-180*(X/W)", "40+90*(Y/H)", "90+140*(Y/H)"),
        ("10+60*(X/W)", "200-150*(Y/H)", "30+200*(X/W)"),
        ("150-120*(Y/H)", "150-120*(X/W)", "10+220*(X/W)"),
        ("60+40*(X/W)", "20+30*(Y/H)", "210-180*(X/W)"),
        ("240-200*(Y/H)", "240-200*(X/W)", "120+60*(Y/H)"),
        ("30+20*(X/W)", "80+160*(X/W)", "80+160*(Y/H)"),
        ("200-160*(X/W)", "20+20*(X/W)", "200-160*(Y/H)"),
    ]
    for index in range(8):
        piece = episode / f"scene-{index}.mp4"
        r, g, b = ramps[index]
        gradient = f"geq=r='{r}':g='{g}':b='{b}'"
        result = subprocess.run(
            [
                _ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", f"color=c=black:s=720x1280:d=2:r=24",
                "-f", "lavfi", "-i", "sine=f=300:d=2,volume=0.8",
                "-vf", f"{gradient},drawbox=x={40 + index * 60}:y={100 + index * 110}"
                       f":w={200 + index * 20}:h={200 + index * 20}:c=0xffffff:t=fill",
                "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", str(piece),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            pytest.skip(f"imageio-ffmpeg build cannot create the graded fixture: {result.stderr[-200:]}")
        pieces.append(piece)
    listing = episode / "list.txt"
    listing.write_text("".join(f"file '{piece}'\n" for piece in pieces), encoding="utf-8")
    video = episode / "edited.mp4"
    result = subprocess.run(
        [
            _ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "concat",
            "-safe", "0", "-i", str(listing), "-t", "16", "-c", "copy", str(video),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip(f"imageio-ffmpeg build cannot concat the graded fixture: {result.stderr[-200:]}")
    return video


def _requires_subtitles_filter() -> None:
    filters = subprocess.run(
        [_ffmpeg(), "-hide_banner", "-filters"], capture_output=True, text=True, check=False
    )
    if filters.returncode != 0 or not any(
        " subtitles " in line for line in (filters.stdout + filters.stderr).splitlines()
    ):
        pytest.skip("imageio-ffmpeg build lacks the libass subtitles filter")


def test_a_real_edit_renders_a_variant_that_passes_measured_media_qc(tmp_path):
    _requires_subtitles_filter()
    root = tmp_path / "repo"
    video = _graded_edited_source(root)
    source = _source(root, video, page_text="Synthetic render test only; no real CH2 release.")

    with patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]):
        report = renderer.render_facebook_variant(root=root)

    assert report["ok"] is True, report
    assert report["state"] == "RENDERED_LOCAL_NOT_POSTED"
    assert report["external_network_calls"] == 0
    assert report["publishing_performed"] is False
    output = root / report["video_path"]
    assert output.is_file() and output.stat().st_size > 0
    assert report["video_sha256"] != source["source_video_sha256"]
    assert report["qc"]["ok"] is True
    # The encoded file itself was measured, and it had to reach the luxury tier.
    assert report["media_qc"]["verdict"] == "PASS_CHANNEL_MEDIA_QC"
    assert report["media_qc"]["luxury_tier"] == "LUXURY"
    assert report["media_qc"]["failures"] == []
    assert report["media_qc"]["picture_variety"]["distinct_pictures"] >= 6


def test_a_flat_one_second_source_is_refused_and_deleted(tmp_path):
    _requires_subtitles_filter()
    root = tmp_path / "repo"
    video = _flat_source(root)
    source = _source(root, video, page_text="Synthetic render test only; no real CH2 release.")

    with patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]):
        report = renderer.render_facebook_variant(root=root)

    assert report["ok"] is False, report
    assert report["state"] == "MEDIA_QC_REJECTED"
    assert report["rendered"] is False
    assert report["publishing_performed"] is False
    assert report["failures"], "a refusal must say which measurement failed"
    # Nothing half-rendered is left behind for a later step to pick up.
    variants = root / "facebook/production/variants"
    assert not list(variants.glob("*.mp4"))
    assert not list(variants.glob("*.json"))
    assert not (root / "facebook/production/first-post-manifest.json").exists()


def test_unmeasurable_output_is_a_refusal_not_a_pass(tmp_path):
    """No ffmpeg, or an undecodable file, must never read as 'looks fine'."""
    root = tmp_path / "repo"
    output = root / "facebook/production/variants/out.mp4"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"not a video at all")

    with patch.object(renderer, "_load_sibling", side_effect=ImportError("no qc module")):
        verdict = renderer._measure_encoded_variant(output, require_luxury=True)

    assert verdict["ok"] is False
    assert verdict["reason"] == "media_qc_module_unavailable"
