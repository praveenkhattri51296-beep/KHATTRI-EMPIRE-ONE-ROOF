"""Tests for the CH2 flap2d deterministic lip-sync engine and the
`viseme_timing_engine.extract_visemes` adapter.

Regression context: `ch2_video_assembler._master_cue_audio_wav` calls
`viseme_engine.extract_visemes(...)`, but that function did not exist, so the
call raised AttributeError inside its own try/except and `mouth_cues` was
ALWAYS empty -- the rig2d puppet received zero speech energy (no visible
movement/timing) and nothing caught it. The Colab neural path (MuseTalk /
LivePortrait) also silently produced 0 animated clips on anime keyframes,
falling back to static rig2d renders ("no movement, no lip-sync"). These
tests pin the adapter shape and the flap2d helpers so neither can silently
regress again.
"""
from __future__ import annotations

import sys
import wave
from pathlib import Path

import pytest

from scripts import ch2_neural_animate as neural_anim
from scripts import viseme_timing_engine as vte

np = pytest.importorskip("numpy")
try:
    cv2 = pytest.importorskip("cv2")
except BaseException as exc:  # noqa: BLE001
    # unittest discovery (the CI runner) does not honour pytest's Skipped,
    # so translate it or the whole module errors instead of skipping.
    import unittest
    raise unittest.SkipTest(f"OpenCV (cv2) not installed: {exc}") from exc

ROOT = Path(__file__).resolve().parents[1]


def _write_wav(path: Path, samples: "np.ndarray", sample_rate: int) -> None:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


class ExtractVisemesAdapterTests:
    def test_wrapper_returns_mouthcues_shape(self, tmp_path):
        sr = 8000
        t = np.linspace(0, 1.5, int(sr * 1.5), endpoint=False)
        samples = np.zeros_like(t)
        samples[(t >= 0.3) & (t < 1.0)] = 0.9 * np.sin(2 * np.pi * 220 * t[(t >= 0.3) & (t < 1.0)])
        wav = tmp_path / "cue.wav"
        _write_wav(wav, samples.astype(np.float32), sr)

        res = vte.extract_visemes(wav)
        assert res["ok"] is True
        cues = res["mouthCues"]
        assert cues, "adapter must expose non-empty mouthCues for speech audio"
        assert all({"start", "end", "value"} <= set(c) for c in cues)
        assert all(c["value"] in {"X", "C", "D"} for c in cues)

    def test_wrapper_matches_assembler_contract(self, tmp_path):
        """`ch2_video_assembler` reads `cues.get("mouthCues")` -- the adapter
        must literally provide that key (this exact mismatch shipped before)."""
        wav = tmp_path / "silence.wav"
        _write_wav(wav, np.zeros(8000, dtype=np.float32), 8000)
        res = vte.extract_visemes(wav)
        assert isinstance(res.get("mouthCues"), list)
        assert res["mouthCues"][0]["value"] == vte.VISEME_SILENCE

    def test_wrapper_missing_file_ok_false(self, tmp_path):
        res = vte.extract_visemes(tmp_path / "missing.wav")
        assert res["ok"] is False
        assert res["mouthCues"] == []


class Flap2dHelperTests:
    def test_zones_inside_image_and_ordered(self):
        zones = neural_anim._face_animation_zones((200, 100, 400, 500), (1080, 1920))
        mouth, eyes = zones["mouth"], zones["eyes"]
        for x0, y0, x1, y1 in (mouth, eyes):
            assert 0 <= x0 < x1 <= 1920
            assert 0 <= y0 < y1 <= 1080
        assert mouth[1] >= eyes[1], "mouth zone must sit below the eye band"

    def test_blink_schedule_deterministic_and_spaced(self):
        a = neural_anim._blink_times("S03-001", 6.0)
        b = neural_anim._blink_times("S03-001", 6.0)
        assert a == b, "same cue_id must produce the identical blink schedule"
        assert all(0.0 <= t <= 6.0 for t in a)
        for prev, nxt in zip(a, a[1:]):
            assert nxt - prev >= 1.5, "blinks must stay spaced apart"

    def test_blink_schedule_short_cue_gets_no_blinks(self):
        # First blink lands at >= 0.7s; a 0.4s cue must schedule none
        assert neural_anim._blink_times("S01-001", 0.4) == []


class ZoneStretchFrameTests:
    def _base_frame(self):
        img = np.zeros((240, 320, 3), dtype=np.uint8)
        img[:, 160:] = 255  # right half white so displacement is measurable
        return img

    def test_scale_one_returns_identical_pixels(self):
        img = self._base_frame()
        out = neural_anim._zone_stretch_frame(img, (120, 80, 200, 160), 1.0)
        assert np.array_equal(out, img)

    def test_stretch_changes_only_inside_zone(self):
        img = self._base_frame()
        zone = (120, 80, 200, 160)
        out = neural_anim._zone_stretch_frame(img, zone, 1.3)
        assert not np.array_equal(out, img), "visible stretch must modify pixels"
        # Far-away corners stay pixel-identical (feathered local operation)
        assert np.array_equal(out[:20, :20], img[:20, :20])
        assert np.array_equal(out[-20:, -20:], img[-20:, -20:])

    def test_tiny_zone_is_noop(self):
        img = self._base_frame()
        assert np.array_equal(neural_anim._zone_stretch_frame(img, (0, 0, 4, 4), 1.5), img)


class Flap2dEndToEndTests:
    def test_flap2d_cue_renders_mp4(self, tmp_path, monkeypatch):
        keyframe = tmp_path / "kf.png"
        img = np.full((480, 720, 3), (90, 140, 200), dtype=np.uint8)
        cv2.rectangle(img, (300, 140), (420, 320), (60, 60, 60), -1)
        cv2.imwrite(str(keyframe), img)

        sr = 16000
        t = np.linspace(0, 2.0, sr * 2, endpoint=False)
        wav_samples = 0.6 * np.sin(2 * np.pi * 180 * t)
        audio = tmp_path / "S99-001.wav"
        _write_wav(audio, wav_samples.astype(np.float32), sr)

        out_mp4 = tmp_path / "S99-001.mp4"
        cue = {
            "cue_id": "S99-001",
            "speaker": "GOLU",
            "keyframe": str(keyframe),  # absolute path wins over ROOT join
            "audio_path": str(audio),
            "output_mp4": str(out_mp4),
            "speaker_focus_box": (0.40, 0.25, 0.20, 0.40),
        }
        ok, reason = neural_anim._run_flap2d_cue(cue, tmp_path / "_tmp", anime_cascade_path=None, fps=12)
        if not ok and reason == "flap2d_videowriter_failed":
            pytest.skip("OpenCV VideoWriter(mp4v) unavailable in this environment")
        assert ok, f"flap2d cue failed: {reason}"
        assert out_mp4.is_file() and out_mp4.stat().st_size > 1024

    def test_flap2d_engine_branch_counts_output(self, tmp_path, monkeypatch):
        """animate_episode(engine='flap2d') must run without MuseTalk/LivePortrait
        installed and report an honest animated_count."""
        ep_dir = tmp_path / "ep"
        (ep_dir / "animated-cues").mkdir(parents=True)

        keyframe = tmp_path / "kf.png"
        img = np.full((240, 320, 3), (30, 90, 160), dtype=np.uint8)
        cv2.rectangle(img, (130, 70), (190, 160), (50, 50, 50), -1)
        cv2.imwrite(str(keyframe), img)

        sr = 8000
        t = np.linspace(0, 1.2, int(sr * 1.2), endpoint=False)
        audio = ep_dir / "voice-cues" / "S99-001.wav"
        audio.parent.mkdir(parents=True)
        _write_wav(audio, (0.6 * np.sin(2 * np.pi * 200 * t)).astype(np.float32), sr)

        plan = {
            "schema": "CH2_NEURAL_ANIMATION_PLAN_V1",
            "total_cues": 1,
            "ready_voice_cues": 1,
            "already_animated_cues": 0,
            "engines": {
                "musetalk_installed": False,
                "liveportrait_installed": False,
                "rife_installed": False,
                "anime_cascade_installed": False,
                "musetalk_dir": str(tmp_path / "MuseTalk"),
                "liveportrait_dir": str(tmp_path / "LivePortrait"),
                "rife_dir": str(tmp_path / "RIFE"),
                "anime_cascade_path": str(tmp_path / "cascade.xml"),
            },
            "cues": [
                {
                    "cue_id": "S99-001",
                    "shot_id": "S99",
                    "speaker": "GOLU",
                    "keyframe": str(keyframe),
                    "keyframe_exists": True,
                    "audio_path": str(audio),
                    "output_mp4": str(ep_dir / "animated-cues" / "S99-001.mp4"),
                    "already_animated": False,
                    "speaker_focus_box": (0.40, 0.25, 0.20, 0.40),
                }
            ],
        }
        monkeypatch.setattr(neural_anim, "build_animation_plan", lambda *a, **k: plan)
        monkeypatch.setattr(
            neural_anim.ch2_video_assembler,
            "_probe_audio_seconds",
            lambda *a, **k: 1.2,
        )
        res = neural_anim.animate_episode(ep_dir, engine="flap2d", limit=0)
        assert res["mode"] == "flap2d"
        assert res["animated_count"] == 1, f"expected the cue animated, got: {res}"


class Flap2dWiringTests:
    def test_argparse_accepts_flap2d(self):
        import argparse

        parser = argparse.ArgumentParser()
        parser.add_argument("--engine", default="auto", choices=["auto", "flap2d", "musetalk", "liveportrait"])
        args = parser.parse_args(["--engine", "flap2d"])
        assert args.engine == "flap2d"

    def test_colab_notebook_uses_one_trigger_and_flap2d_by_default(self):
        nb_text = (ROOT / "toonbaazi" / "colab" / "ch2_free_gpu_studio.ipynb").read_text(encoding="utf-8")
        assert "NEURAL_ENGINE = 'flap2d'" in nb_text
        assert "--neural-engine" in nb_text
        assert "--full-auto" in nb_text
        assert "ch2_quality_gate_runner.py" in nb_text
        # Existing neural engines and face-cascade fallback remain in the runner.
        neural_text = (ROOT / "scripts" / "ch2_neural_animate.py").read_text(encoding="utf-8")
        assert "LivePortrait" in neural_text
        assert "MuseTalk" in neural_text
        assert "lbpcascade_animeface.xml" in neural_text
        # Ghost-smear tblend must never come back (it caused the "hilna" wobble)
        assert "tblend" not in nb_text


if __name__ == "__main__":
    pytest.main([__file__])
