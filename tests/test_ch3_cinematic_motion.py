"""CH3 must move. These tests pin the thing the owner actually rejected.

The old CH3 renderer drew one flat gradient card per shot and held it for six
seconds. That is a slideshow, and measured on a real encode it produces an
interframe motion variance of ~0.003 -- i.e. nothing moves at all between
samples. The cinematic engine has to score dramatically higher on the same
measurement, otherwise "premium" is just a word in a docstring.

Everything here renders real frames through real ffmpeg. A mocked encoder
would happily pass a frozen video.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
PIL = pytest.importorskip("PIL")
pytest.importorskip("imageio_ffmpeg")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import ch2_render_technical_qc as qc  # noqa: E402
from scripts import ch3_asset_render_engine as engine  # noqa: E402
from scripts import cinematic_scene_engine as cine  # noqa: E402

# Just over the engine's cinematic threshold (min side >= 240) so the moving
# path is actually exercised, but still small enough to encode in ~1s.
TINY = dict(width=320, height=568, fps=12, seconds_per_shot=3.0)


def _captions(n: int) -> list[str]:
    return [f"caption number {i}" for i in range(n)]


def _draft(n: int = 6) -> dict:
    return {
        "slot_id": "CH3-MOTION-TEST",
        "shots": [{"shot_id": str(i + 1), "beat": f"beat {i + 1}", "caption": c}
                  for i, c in enumerate(_captions(n))],
    }


class TestCameraEngine:
    def test_every_move_builds_a_filter_that_references_time(self):
        for move in cine.MOVE_CYCLE:
            flt = cine.camera_filter(move, frames=30, width=160, height=284)
            assert "zoompan" in flt
            assert "on" in flt, move.kind
            # Super-sampled before the crop, else motion steps instead of glides.
            assert "flags=lanczos" in flt

    def test_consecutive_cuts_never_share_a_move(self):
        moves = [cine.move_for(i).kind for i in range(14)]
        assert all(a != b for a, b in zip(moves, moves[1:])), moves

    def test_unknown_move_is_refused_not_silently_clamped(self):
        with pytest.raises(ValueError):
            cine.camera_filter(cine.CameraMove("barrel_roll"), frames=30, width=64, height=64)

    def test_cut_plan_breaks_a_long_beat_into_many_short_cuts(self):
        imgs = [Path("a.png"), Path("b.png"), Path("c.png")]
        cuts = cine.cut_plan(imgs, total_seconds=450.0, target_cut_seconds=3.2)
        assert len(cuts) >= 140, len(cuts)
        assert all(c.seconds <= cine.MAX_COMFORT_CUT_SECONDS for c in cuts)
        assert abs(sum(c.seconds for c in cuts) - 450.0) < 0.5
        # No still is used twice in a row -- a reused still is re-framed, not repeated.
        assert all(a.image != b.image for a, b in zip(cuts, cuts[1:]))

    def test_cut_plan_covers_every_still_at_least_once(self):
        imgs = [Path(f"{i}.png") for i in range(43)]
        cuts = cine.cut_plan(imgs, total_seconds=450.0)
        assert len({c.image for c in cuts}) == 43


class TestMotionIsReal:
    def test_cinematic_render_moves_far_more_than_the_old_flat_card(self, tmp_path):
        """The old renderer froze; the new one must not."""
        ffmpeg = cine.ffmpeg_exe()
        if not ffmpeg:
            pytest.skip("no ffmpeg")

        # New path: real render through render_shots_video.
        new_out = tmp_path / "new.mp4"
        # 3s holds over 8 shots = 24s: long enough that the QC's sampled
        # frame pairs land *inside* shots (where a frozen card shows nothing
        # moving) instead of always straddling a cut.
        res = engine.render_shots_video(_draft(8), new_out, **TINY)
        assert res["ok"], res
        assert res["camera_motion"] == "smooth_push_truck"

        new_metrics = qc._measure_video_motion_and_depth(
            new_out, res["duration_seconds"], ffmpeg
        )

        # Old path: legacy frame function straight into ffmpeg.
        import subprocess

        w, h, fps, n_shots = TINY["width"], TINY["height"], TINY["fps"], 8
        dur = TINY["seconds_per_shot"] * n_shots
        old_out = tmp_path / "old.mp4"
        proc = subprocess.Popen(
            [ffmpeg, "-y", "-f", "rawvideo", "-pixel_format", "rgb24",
             "-video_size", f"{w}x{h}", "-framerate", str(fps), "-i", "-",
             "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
             "-pix_fmt", "yuv420p", str(old_out)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for i in range(int(dur * fps)):
            t = i / fps
            si = min(n_shots - 1, int(t // TINY["seconds_per_shot"]))
            proc.stdin.write(engine._legacy_render_frame(
                width=w, height=h, caption=f"caption {si}",
                shot_index=si, shot_total=n_shots, mouth_value="D",
            ))
        proc.stdin.close()
        proc.wait(timeout=120)
        old_metrics = qc._measure_video_motion_and_depth(old_out, dur, ffmpeg)

        assert old_metrics["avg_interframe_motion"] < 0.05, old_metrics
        assert new_metrics["avg_interframe_motion"] > old_metrics["avg_interframe_motion"] * 5, {
            "old": old_metrics, "new": new_metrics,
        }

    def test_scene_plates_are_layered_not_a_flat_gradient(self):
        """A plate must have real depth: many distinct luma bands, not one ramp."""
        plate = engine._scene_plate(160, 284, 0)
        arr = np.asarray(plate.convert("L"), dtype=np.float64)
        row_means = arr.mean(axis=1)
        # A pure two-colour gradient has a linear ramp; a layered plate has
        # plateaus (sky, ridge, mid band, shadow frame).
        diffs = np.abs(np.diff(row_means))
        assert diffs.max() > 4.0, diffs.max()
        assert arr.std() > 8.0, arr.std()

    def test_each_shot_gets_a_different_plate(self):
        a = np.asarray(engine._scene_plate(120, 200, 0).convert("L"))
        b = np.asarray(engine._scene_plate(120, 200, 1).convert("L"))
        assert not np.array_equal(a, b)

    def test_rendered_frame_carries_the_scene_and_the_caption(self):
        frame = engine._render_frame(
            width=160, height=284, caption="hello world",
            shot_index=0, shot_total=4, mouth_value="D",
        )
        assert len(frame) == 160 * 284 * 3
        arr = np.frombuffer(frame, dtype=np.uint8).reshape(284, 160, 3)
        # Caption band is near-black with a bright accent rule, so the bottom
        # of the frame must be much darker than the sky.
        assert arr[240:].mean() < arr[:80].mean()
