"""Real, temporary Facebook-native render smoke test.

This test uses only synthetic local media, patches the source eligibility
provider, and writes under pytest's temporary directory. It never touches the
real Toonbaazi source or Facebook production tree, calls a network API, or
posts content. The separate unit tests cover the release/rights gates.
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


def test_synthetic_ch2_fixture_renders_a_real_local_facebook_variant(tmp_path):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    filters = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True, check=False)
    if filters.returncode != 0 or not any(" subtitles " in line for line in (filters.stdout + filters.stderr).splitlines()):
        pytest.skip("imageio-ffmpeg build lacks the libass subtitles filter")

    root = tmp_path / "repo"
    episode = root / "toonbaazi/production/episodes/tb-s01e01"
    episode.mkdir(parents=True)
    video = episode / "synthetic.mp4"
    captions = episode / "synthetic.srt"
    result = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
            "-i", "color=c=navy:s=320x240:r=12:d=1", "-an", "-c:v", "libx264",
            "-pix_fmt", "yuv420p", str(video),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip("imageio-ffmpeg build cannot create the small synthetic H.264 source")
    captions.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nSynthetic source caption\n",
        encoding="utf-8",
    )
    release = episode / "facebook-source-release.json"
    release.write_text("{}", encoding="utf-8")
    source = {
        "source_channel": "CH2",
        "episode": "tb-s01e01",
        "source_video_path": video.relative_to(root).as_posix(),
        "source_video_sha256": _sha256(video),
        "captions_srt_path": captions.relative_to(root).as_posix(),
        "captions_srt_sha256": _sha256(captions),
        "source_release_path": "toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json",
        "source_release_sha256": _sha256(release),
        "facebook_post_text": "Synthetic render test only; no real CH2 release.",
        "page_post_hook": "Pehle 3 second me hi twist reveal hota hai.",
        "premium_score": 100,
        "premium_graded": True,
        # A synthetic CH2 source must still carry the scene evidence a real CH2
        # release carries, or the variant cannot be checked for visual variety.
        "source_scene_image_sha256s": ["a" * 64, "b" * 64, "c" * 64],
    }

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
