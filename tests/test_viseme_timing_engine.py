"""Tests for scripts/viseme_timing_engine.py -- the CPU-only, no-GPU,
no-API-key lip-sync-timing substitute used because rhubarb-lip-sync's own
binary releases are unreachable from this sandbox's locked-down network
allowlist (confirmed: release-asset downloads 302-redirect to a host outside
github.com/codeload.github.com/api.github.com/registry.npmjs.org/pypi.org/
files.pythonhosted.org, and no apt/system package index is reachable to
build it from source either).
"""
from __future__ import annotations

import importlib.util
import struct
import sys
import wave
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location(
    "viseme_timing_engine", ROOT / "scripts" / "viseme_timing_engine.py"
)
vte = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vte)


def _write_wav(path: Path, samples: "np.ndarray", sample_rate: int) -> None:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


class TestComputeVisemeCues:
    def test_pure_silence_is_all_silence(self):
        sr = 8000
        samples = np.zeros(sr, dtype=np.float32)
        cues = vte.compute_viseme_cues(samples, sr)
        assert cues
        assert all(c["value"] == vte.VISEME_SILENCE for c in cues)

    def test_loud_tone_is_wide(self):
        sr = 8000
        t = np.linspace(0, 1.0, sr, endpoint=False)
        samples = (0.9 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        cues = vte.compute_viseme_cues(samples, sr)
        assert any(c["value"] == vte.VISEME_WIDE for c in cues)
        assert not any(c["value"] == vte.VISEME_SILENCE for c in cues)

    def test_quiet_tone_is_narrow_not_silence_or_wide(self):
        sr = 8000
        t = np.linspace(0, 1.0, sr, endpoint=False)
        samples = (0.08 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        cues = vte.compute_viseme_cues(samples, sr)
        assert all(c["value"] == vte.VISEME_NARROW for c in cues)

    def test_cues_are_contiguous_and_cover_full_duration(self):
        sr = 8000
        t = np.linspace(0, 2.0, sr * 2, endpoint=False)
        samples = np.zeros_like(t)
        samples[(t >= 0.5) & (t < 1.0)] = 0.9 * np.sin(2 * np.pi * 220 * t[(t >= 0.5) & (t < 1.0)])
        cues = vte.compute_viseme_cues(samples.astype(np.float32), sr)
        assert cues[0]["start"] == 0.0
        assert abs(cues[-1]["end"] - 2.0) < 0.1
        for a, b in zip(cues, cues[1:]):
            assert a["end"] == b["start"]

    def test_empty_samples_returns_empty_cues(self):
        assert vte.compute_viseme_cues(np.array([], dtype=np.float32), 8000) == []

    def test_zero_sample_rate_raises_value_error(self):
        with pytest.raises(ValueError):
            vte.compute_viseme_cues(np.zeros(10, dtype=np.float32), 0)

    def test_single_frame_blip_is_smoothed_by_hysteresis(self):
        # A one-window loud blip surrounded by silence on both sides should
        # be smoothed away rather than flicker the mouth for one frame.
        sr = 8000
        window_n = int(round(vte.WINDOW_SECONDS * sr))
        samples = np.zeros(window_n * 5, dtype=np.float32)
        samples[window_n * 2 : window_n * 3] = 0.9
        cues = vte.compute_viseme_cues(samples, sr)
        assert all(c["value"] == vte.VISEME_SILENCE for c in cues)


class TestGenerateVisemeTiming:
    def test_missing_file_reports_honest_failure_not_exception(self, tmp_path):
        result = vte.generate_viseme_timing(tmp_path / "does-not-exist.wav")
        assert result["ok"] is False
        assert result["reason"] == "wav_file_missing"
        assert result["cues"] == []

    def test_unreadable_garbage_file_reports_honest_failure(self, tmp_path):
        p = tmp_path / "garbage.wav"
        p.write_bytes(b"this is not a wav file at all, just bytes")
        result = vte.generate_viseme_timing(p)
        assert result["ok"] is False
        assert result["cues"] == []

    def test_real_wav_roundtrip_produces_cues_and_duration(self, tmp_path):
        sr = 16000
        t = np.linspace(0, 1.0, sr, endpoint=False)
        samples = (0.8 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        wav_path = tmp_path / "tone.wav"
        _write_wav(wav_path, samples, sr)
        result = vte.generate_viseme_timing(wav_path)
        assert result["ok"] is True
        assert result["sample_rate"] == sr
        assert abs(result["duration_seconds"] - 1.0) < 0.01
        assert result["cues"]
        assert "accuracy_note" in result  # never silently claims phoneme accuracy

    def test_stereo_wav_is_handled_via_mono_downmix(self, tmp_path):
        sr = 8000
        t = np.linspace(0, 0.5, int(sr * 0.5), endpoint=False)
        left = (0.8 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        right = (0.8 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        stereo = np.stack([left, right], axis=1)
        pcm = (np.clip(stereo, -1, 1) * 32767).astype(np.int16)
        wav_path = tmp_path / "stereo.wav"
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())
        result = vte.generate_viseme_timing(wav_path)
        assert result["ok"] is True
        assert any(c["value"] == vte.VISEME_WIDE for c in result["cues"])


class TestCLI:
    def test_main_no_args_returns_usage_error(self, capsys):
        rc = vte.main([])
        assert rc == 2
        out = capsys.readouterr().out
        assert "usage" in out

    def test_main_missing_file_returns_nonzero(self, tmp_path, capsys):
        rc = vte.main([str(tmp_path / "nope.wav")])
        assert rc == 1

    def test_main_real_file_returns_zero_and_prints_json(self, tmp_path, capsys):
        import json

        sr = 8000
        samples = (0.8 * np.sin(2 * np.pi * 220 * np.linspace(0, 0.2, int(sr * 0.2), endpoint=False))).astype(np.float32)
        wav_path = tmp_path / "ok.wav"
        _write_wav(wav_path, samples, sr)
        rc = vte.main([str(wav_path)])
        assert rc == 0
        doc = json.loads(capsys.readouterr().out)
        assert doc["ok"] is True
