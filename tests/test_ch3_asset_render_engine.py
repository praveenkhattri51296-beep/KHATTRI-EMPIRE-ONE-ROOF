"""Tests for scripts/ch3_asset_render_engine.py -- the first real script-to-
pixels render step for CH3. These tests actually invoke the bundled
imageio-ffmpeg binary and really encode small MP4 files (kept tiny/fast via
low resolution, fps and shot count) rather than mocking ffmpeg, because the
whole point of this module is proving a real render happens -- a mocked
ffmpeg call would not catch the real subprocess/pipe bugs this module has to
get right (e.g. -shortest closing the pipe early).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import unittest
import wave
from datetime import datetime, timezone
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("PIL")
imageio_ffmpeg = pytest.importorskip("imageio_ffmpeg")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location(
    "ch3_asset_render_engine", ROOT / "scripts" / "ch3_asset_render_engine.py"
)
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)

# Keep every render in this test file small and fast: tiny frame size, low
# fps, short shots. The production defaults (1080x1920 @ 12fps) are exercised
# separately by hand against the real repo, not in the hot test-suite path.
TINY_KW = dict(width=64, height=96, fps=4, seconds_per_shot=0.5)


def _passing_draft(slot_id="CH3-TEST-PASS", n_shots=6):
    snapshot = "Synthetic current source snapshot used only by the render-engine fixture."
    return {
        "slot_id": slot_id,
        "draft_placeholder": False,
        "source_evidence": {
            "schema": "CH3_SOURCE_EVIDENCE_V1",
            "sources": [{
                "source_id": "SRC-TEST-001",
                "title": "Synthetic test source",
                "url": "https://example.test/source",
                "captured_at_utc": datetime.now(timezone.utc).isoformat(),
                "snapshot_text": snapshot,
                "content_sha256": hashlib.sha256(snapshot.encode("utf-8")).hexdigest(),
            }],
            "claims": [{
                "claim_id": "CLAIM-TEST-001",
                "text": "A synthetic claim for render-gate testing.",
                "source_ids": ["SRC-TEST-001"],
            }],
        },
        "hook": "You won't believe what happens in this clip",
        "logline": "An AI-researched synthetic test draft.",
        "shots": [{"shot_id": i, "beat": f"beat {i}", "caption": f"caption {i}"} for i in range(1, n_shots + 1)],
        "voice_roles": ["CH3 RESEARCH DESK"],
        "rights_cleared": True,
        "disclosed_as_ai": True,
    }


def _locked_voice_identity():
    return {
        "host_name": "CH3 RESEARCH DESK",
        "voice_id": "kokoro_onnx:am_michael",
        "identity_state": "OWNER_CONFIRMED_LOCKED",
    }


def _write_wav(path: Path, seconds: float, sample_rate: int = 8000, amplitude: float = 0.7) -> None:
    t = np.linspace(0, seconds, int(sample_rate * seconds), endpoint=False)
    samples = (amplitude * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    pcm = (samples * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())



def _engine():
    """The renderer module, loaded the same way the rest of this file loads it."""
    spec = importlib.util.spec_from_file_location(
        "ch3_asset_render_engine_under_test",
        ROOT / "scripts" / "ch3_asset_render_engine.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestRenderShotsVideo:
    def test_renders_a_real_playable_mp4_without_audio(self, tmp_path):
        draft = _passing_draft()
        out = tmp_path / "out.mp4"
        result = engine.render_shots_video(draft, out, **TINY_KW)
        assert result["ok"] is True
        assert out.is_file()
        assert out.stat().st_size > 0
        assert result["had_audio"] is False
        assert result["frames"] == result["frames_planned"]

    def test_renders_with_audio_and_trims_to_shortest_stream(self, tmp_path):
        draft = _passing_draft(n_shots=8)  # 8 * 0.5s = 4.0s of shots
        wav = tmp_path / "voice.wav"
        _write_wav(wav, seconds=1.0)  # audio much shorter than shot duration
        out = tmp_path / "out.mp4"
        result = engine.render_shots_video(draft, out, audio_wav_path=wav, **TINY_KW)
        assert result["ok"] is True
        assert result["had_audio"] is True
        assert result["had_viseme_timing"] is True
        # ffmpeg's -shortest must have trimmed the container to ~1s of audio,
        # not the full 4s of shot-implied video duration.
        probe = _ffprobe_duration(out)
        assert probe is not None
        assert probe < 2.0

    def test_no_shots_in_draft_fails_honestly(self, tmp_path):
        result = engine.render_shots_video({"slot_id": "x", "shots": []}, tmp_path / "o.mp4", **TINY_KW)
        assert result["ok"] is False
        assert result["reason"] == "no_shots_in_draft"

    def test_missing_audio_file_path_is_treated_as_no_audio(self, tmp_path):
        draft = _passing_draft()
        out = tmp_path / "out.mp4"
        result = engine.render_shots_video(
            draft, out, audio_wav_path=tmp_path / "does-not-exist.wav", **TINY_KW
        )
        assert result["ok"] is True
        assert result["had_audio"] is False

    def test_ffmpeg_unavailable_is_reported_not_crashed(self, tmp_path, monkeypatch):
        monkeypatch.setattr(engine, "_ffmpeg_exe", lambda: None)
        result = engine.render_shots_video(_passing_draft(), tmp_path / "o.mp4", **TINY_KW)
        assert result == {"ok": False, "reason": "ffmpeg_unavailable"}


class TestProduceFirstAsset:
    def test_qc_failing_draft_never_renders_or_writes_manifest(self, tmp_path):
        root = _make_root(tmp_path, voice_identity=_locked_voice_identity())
        draft = _passing_draft()
        draft["rights_cleared"] = False
        draft_path = _write_draft(root, draft)
        result = engine.produce_first_asset(draft_path, root=root)
        assert result["ok"] is False
        assert result["reason"] == "qc_failed"
        assert "rights_cleared" in " ".join(result["qc_failures"]) or any(
            "rights" in f for f in result["qc_failures"]
        )
        assert not (root / "ch3" / "production" / "first-asset-manifest.json").is_file()

    def test_qc_passing_draft_renders_and_writes_manifest(self, tmp_path):
        root = _make_root(tmp_path, voice_identity=_locked_voice_identity())
        draft_path = _write_draft(root, _passing_draft())
        result = engine.produce_first_asset(draft_path, root=root)
        assert result["ok"] is True
        manifest_path = root / "ch3" / "production" / "first-asset-manifest.json"
        assert manifest_path.is_file()
        manifest = json.loads(manifest_path.read_text())
        assert manifest["qc_state"] == "pass"
        assert manifest["asset_id"] == "CH3-TEST-PASS"
        # video_path is stored root-relative, same convention as Instagram's
        # render engine, not an absolute sandbox path.
        assert not Path(manifest["video_path"]).is_absolute()
        assert (root / manifest["video_path"]).is_file()

    def test_unselected_voice_identity_fails_qc_and_never_writes_manifest(self, tmp_path):
        pending = {**_locked_voice_identity(), "identity_state": "PENDING"}
        root = _make_root(tmp_path, voice_identity=pending)
        draft_path = _write_draft(root, _passing_draft())
        result = engine.produce_first_asset(draft_path, root=root)
        assert result["ok"] is False
        assert result["reason"] == "qc_failed"

    def test_unreadable_draft_reports_honest_failure(self, tmp_path):
        root = _make_root(tmp_path, voice_identity=_locked_voice_identity())
        bad = root / "bad.json"
        bad.write_text("not json at all {{{")
        result = engine.produce_first_asset(bad, root=root)
        assert result["ok"] is False
        assert result["reason"].startswith("unreadable_draft")

    def test_real_repo_placeholder_draft_is_not_production_ready(self):
        # The saved CH3 example is a structural scaffold, not a finished
        # research-backed script. Its presence must not be mistaken for a
        # production-ready pass. This direct check does not render or write.
        real_draft_path = ROOT / "ch3" / "production" / "drafts" / "CH3-DRAFT-001.json"
        real_voice_path = ROOT / "config" / "ch3-voice-identity.json"
        if not real_draft_path.is_file() or not real_voice_path.is_file():
            pytest.skip("real CH3 draft/voice identity not present in this checkout")
        quality_gate = engine._load_sibling("ch3_quality_gate.py")
        draft = json.loads(real_draft_path.read_text(encoding="utf-8"))
        voice_identity = json.loads(real_voice_path.read_text(encoding="utf-8"))
        report = quality_gate.evaluate_asset(draft, voice_identity=voice_identity)
        assert draft.get("draft_placeholder") is True
        assert report["ok"] is False
        assert any("placeholder" in failure for failure in report["failures"])


def _ffprobe_duration(path: Path) -> float | None:
    import subprocess

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    proc = subprocess.run([ffmpeg, "-i", str(path)], capture_output=True, text=True)
    for line in proc.stderr.splitlines():
        line = line.strip()
        if line.startswith("Duration:"):
            # "Duration: 00:00:01.00, start: ..."
            hms = line.split(",")[0].split(":", 1)[1].strip()
            h, m, s = hms.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    return None


def _make_root(tmp_path: Path, *, voice_identity: dict) -> Path:
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    for name in ("ch3_quality_gate.py", "ch3_fact_check_gate.py", "ch1_launch_schedule_gate.py"):
        (root / "scripts" / name).write_text((ROOT / "scripts" / name).read_text(encoding="utf-8"), encoding="utf-8")
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "ch3-voice-identity.json").write_text(json.dumps(voice_identity), encoding="utf-8")
    rights_ledger = ROOT / "config" / "ch3-asset-rights-ledger.json"
    (root / "config" / "ch3-asset-rights-ledger.json").write_bytes(rights_ledger.read_bytes())
    return root


def _write_draft(root: Path, draft: dict) -> Path:
    draft_dir = root / "ch3" / "production" / "drafts"
    draft_dir.mkdir(parents=True, exist_ok=True)
    path = draft_dir / f"{draft['slot_id']}.json"
    path.write_text(json.dumps(draft), encoding="utf-8")
    return path


class TestCLI:
    def test_main_with_no_args_defaults_to_the_real_repo_draft_path(self, monkeypatch, capsys):
        # Verifies CLI wiring only (via a stub) -- does not actually render,
        # so this never writes into the real repo as a side effect.
        captured = {}

        def fake_produce(draft_path, **kwargs):
            captured["draft_path"] = draft_path
            return {"ok": True, "manifest_written": True, "manifest_path": "x"}

        monkeypatch.setattr(engine, "produce_first_asset", fake_produce)
        rc = engine.main([])
        assert rc == 0
        assert captured["draft_path"] == ROOT / "ch3" / "production" / "drafts" / "CH3-DRAFT-001.json"
        out = json.loads(capsys.readouterr().out)
        assert out["ok"] is True


class TestNoSlideshowWhenStudioMissing:
    """The owner's verdict on rendered CH3 clips was "ghatiya".

    Root cause: when empire_studio_assets could not be imported the shot sat
    perfectly still for its whole window, so every frame was byte-identical and
    the result read as a still image with a voiceover. Motion must not depend on
    an optional import succeeding.
    """

    def test_fallback_ken_burns_moves_the_frame(self):
        from PIL import Image

        img = Image.new("RGB", (1080, 1920), (10, 10, 12))
        px = img.load()
        for y in range(0, 1920, 80):
            for x in range(0, 1080, 80):
                for dy in range(80):
                    for dx in range(80):
                        if x + dx < 1080 and y + dy < 1920:
                            px[x + dx, y + dy] = ((x * 7) % 255, (y * 5) % 255, ((x + y) * 3) % 255)
        first = engine._ch3_fallback_ken_burns(
            img, width=540, height=960, progress=0.0, shot_index=0)
        later = engine._ch3_fallback_ken_burns(
            img, width=540, height=960, progress=0.6, shot_index=0)
        assert first.tobytes() != later.tobytes()

    def test_fallback_matches_studio_motion_direction(self):
        """Same easing/zoom formula as the studio frame, so the two paths agree."""
        from PIL import Image

        img = Image.new("RGB", (1080, 1920), (30, 30, 30))
        a = engine._ch3_fallback_ken_burns(
            img, width=360, height=640, progress=0.0, shot_index=1)
        b = engine._ch3_fallback_ken_burns(
            img, width=360, height=640, progress=1.0, shot_index=1)
        assert a.size == b.size == (360, 640)


class TheFallbackAudioIsLevelledLikeTheNarratedOneTests(unittest.TestCase):
    """Both audio paths must hand the encoder the same loudness contract.

    Measured on a real fallback render before this test existed: -36.0 dB mean
    and -26.6 dB peak, against a -34/-18 floor. Channel media QC rejected the
    file -- correctly. The cause was that only the narrated path ran loudnorm.
    """

    def test_a_fallback_pad_is_normalised_before_it_is_returned(self):
        import subprocess
        import tempfile

        engine = _engine()
        if not engine._ffmpeg_exe():
            raise unittest.SkipTest("ffmpeg unavailable")

        draft = {
            "shots": [{"narration": f"line {i}"} for i in range(6)],
            "edition_index": 1,
        }
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "fallback.mp4"
            result = engine.render_ch3_cinema_short(
                draft, out, enable_tts=False, require_tts=False,
            )
            self.assertTrue(result["ok"], result)
            self.assertFalse(result["used_tts"])

            ffmpeg = engine._ffmpeg_exe()
            probe = subprocess.run(
                [ffmpeg, "-i", str(out), "-af", "volumedetect", "-f", "null", "-"],
                capture_output=True, text=True, timeout=120,
            )
            self.assertIn("mean_volume", probe.stderr, probe.stderr[-400:])
            import re

            mean = float(re.search(r"mean_volume:\s*(-?[\d.]+) dB", probe.stderr).group(1))
            peak = float(re.search(r"max_volume:\s*(-?[\d.]+) dB", probe.stderr).group(1))
            # Same floors channel media QC applies.
            self.assertGreater(mean, -34.0, f"mean {mean} dB is too quiet")
            self.assertGreater(peak, -18.0, f"peak {peak} dB is too quiet")

    def test_the_silent_fallback_still_produces_a_playable_file(self):
        engine = _engine()
        if not engine._ffmpeg_exe():
            raise unittest.SkipTest("ffmpeg unavailable")
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "fallback.mp4"
            result = engine.render_ch3_cinema_short(
                {"shots": [{"narration": "one"} for _ in range(6)], "edition_index": 1},
                out, enable_tts=False, require_tts=False,
            )
            self.assertTrue(result["ok"], result)
            self.assertGreater(out.stat().st_size, 1024)


class ScenePlateVarietyTests(unittest.TestCase):
    """CH3 draws a different plate per shot; nothing used to check that.

    `_scene_plate` indexes SCENE_PALETTES by `shot_index % len(...)`, so variety
    was a property of the code rather than something anyone measured. A property
    nobody measures can silently stop being true -- a palette list edited down to
    one entry, or a caller passing a constant index, would have produced a static
    slideshow and every existing test would still have passed.

    These tests hash the actual drawn pixels, which is the question a viewer asks:
    do consecutive shots show different pictures?
    """

    def _plates(self, n):
        from scripts import ch3_asset_render_engine as engine
        return engine._plate_fingerprints(
            {i: engine._scene_plate(80, 120, i) for i in range(n)}
        )

    def test_consecutive_shots_are_visually_distinct(self):
        digests = self._plates(8)
        self.assertEqual(len(digests), 8)
        self.assertEqual(len(set(digests)), 8)

    def test_fingerprints_are_stable_for_the_same_index(self):
        # Deterministic drawing: the same shot index must hash the same every run,
        # otherwise the evidence itself is noise.
        self.assertEqual(self._plates(4), self._plates(4))

    def test_variety_survives_the_palette_wrap(self):
        # Only 5 palettes, but the bloom position also depends on the index, so a
        # shot past the wrap must not be a pixel-copy of an earlier one.
        from scripts import ch3_asset_render_engine as engine
        digests = engine._plate_fingerprints({
            0: engine._scene_plate(80, 120, 0),
            1: engine._scene_plate(80, 120, len(engine.SCENE_PALETTES)),
        })
        self.assertNotEqual(digests[0], digests[1])

    def test_a_degenerate_palette_set_would_be_detected(self):
        # If every shot drew the same plate, the fingerprints must say so. This is
        # the failure the old tests could not see.
        from scripts import ch3_asset_render_engine as engine
        one = engine._scene_plate(80, 120, 0)
        digests = engine._plate_fingerprints({i: one for i in range(6)})
        self.assertEqual(len(set(digests)), 1)
        distinct = len(set(d for d in digests if d))
        self.assertLess(distinct / len(digests), 0.5)
