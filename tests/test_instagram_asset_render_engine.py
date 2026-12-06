"""Tests for scripts/instagram_asset_render_engine.py -- the first real
script-to-pixels render step for Instagram. These tests actually invoke the
bundled imageio-ffmpeg binary and really encode small MP4 files (kept
tiny/fast via a short duration) rather than mocking ffmpeg, matching the
convention already used by tests/test_ch3_asset_render_engine.py.

Every test that writes a manifest/render output does so under an isolated
tmp_path root, never the real repo's instagram/production/ directories --
promoting the real repo's draft is a deliberate one-time operator action
(see docs/MULTI-CHANNEL-VOICE-CONTENT-ALIGNMENT.md), not a test side effect.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("numpy")
pytest.importorskip("PIL")
pytest.importorskip("imageio_ffmpeg")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location(
    "instagram_asset_render_engine", ROOT / "scripts" / "instagram_asset_render_engine.py"
)
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)

TINY_KW = dict(seconds_per_post=0.5)


def _passing_draft(slot_id="IG-TEST-PASS"):
    return {
        "slot_id": slot_id,
        "generated_by": "instagram_content_pipeline_v1",
        "draft_placeholder": False,
        "caption": (
            "Behind the scenes with the Toonbaazi crew \u2014 this is an AI-animated "
            "short from our studio, made with disclosed AI tools. More clips coming soon."
        ),
        "disclosed_as_ai": True,
        "shots": [{
            "beat": "hook",
            "on_screen": "A CLEANER CREATOR STORY",
            "caption": "A sharper visual story from the studio.",
            "narration": "A sharper visual story from the studio.",
        }],
    }


def _write_draft(root: Path, draft: dict) -> Path:
    draft_dir = root / "instagram" / "production" / "drafts"
    draft_dir.mkdir(parents=True, exist_ok=True)
    path = draft_dir / f"{draft['slot_id']}.json"
    path.write_text(json.dumps(draft), encoding="utf-8")
    return path


def _make_root(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    for name in ("instagram_quality_gate.py", "ch3_asset_render_engine.py", "ch1_launch_schedule_gate.py"):
        (root / "scripts" / name).write_text((ROOT / "scripts" / name).read_text(encoding="utf-8"), encoding="utf-8")
    return root


class TestProduceFirstPost:
    def test_qc_passing_draft_renders_and_writes_manifest(self, tmp_path):
        root = _make_root(tmp_path)
        draft_path = _write_draft(root, _passing_draft())
        result = engine.produce_first_post(draft_path, root=root, **TINY_KW)
        assert result["ok"] is True
        manifest_path = root / "instagram" / "production" / "first-post-manifest.json"
        assert manifest_path.is_file()
        manifest = json.loads(manifest_path.read_text())
        assert manifest["qc_state"] == "pass"
        assert manifest["post_id"] == "IG-TEST-PASS"
        assert manifest["disclosed_as_ai"] is True
        rendered_video = root / manifest["video_path"]
        assert rendered_video.is_file()
        assert rendered_video.stat().st_size > 0

    def test_qc_failing_draft_never_renders_or_writes_manifest(self, tmp_path):
        root = _make_root(tmp_path)
        draft = _passing_draft()
        draft["disclosed_as_ai"] = False  # strips the required disclosure
        draft_path = _write_draft(root, draft)
        result = engine.produce_first_post(draft_path, root=root, **TINY_KW)
        assert result["ok"] is False
        assert result["reason"] == "qc_failed"
        assert not (root / "instagram" / "production" / "first-post-manifest.json").is_file()

    def test_structural_placeholder_fails_qc_and_never_writes_manifest(self, tmp_path):
        root = _make_root(tmp_path)
        draft = _passing_draft()
        draft["draft_placeholder"] = True
        draft_path = _write_draft(root, draft)
        result = engine.produce_first_post(draft_path, root=root, **TINY_KW)
        assert result["ok"] is False
        assert result["reason"] == "qc_failed"
        assert any("placeholder" in failure for failure in result["qc_failures"])
        assert not (root / "instagram" / "production" / "first-post-manifest.json").exists()

    def test_missing_caption_fails_qc_and_never_writes_manifest(self, tmp_path):
        root = _make_root(tmp_path)
        draft = _passing_draft()
        draft["caption"] = ""
        draft_path = _write_draft(root, draft)
        result = engine.produce_first_post(draft_path, root=root, **TINY_KW)
        assert result["ok"] is False
        assert result["reason"] == "qc_failed"
        assert not (root / "instagram" / "production" / "first-post-manifest.json").is_file()

    def test_unreadable_draft_reports_honest_failure(self, tmp_path):
        root = _make_root(tmp_path)
        bad = root / "bad.json"
        bad.write_text("not json at all {{{")
        result = engine.produce_first_post(bad, root=root, **TINY_KW)
        assert result["ok"] is False
        assert result["reason"].startswith("unreadable_draft")

    def test_real_repo_placeholder_draft_does_not_render(self, tmp_path):
        # The committed example is an editorial scaffold, not a finished Reel.
        # Copy it to a temporary root and prove it cannot pass as production.
        real_draft_path = ROOT / "instagram" / "production" / "drafts" / "IG-DRAFT-001.json"
        if not real_draft_path.is_file():
            pytest.skip("real Instagram draft not present in this checkout")
        draft = json.loads(real_draft_path.read_text(encoding="utf-8"))
        root = _make_root(tmp_path)
        draft_path = _write_draft(root, draft)
        result = engine.produce_first_post(draft_path, root=root, **TINY_KW)
        assert result["ok"] is False
        assert result["reason"] == "qc_failed"
        assert not (root / "instagram" / "production" / "first-post-manifest.json").exists()


class TestCLI:
    def test_main_passes_an_explicit_draft_path_through(self, tmp_path, monkeypatch, capsys):
        captured = {}

        def fake_produce(draft_path, **kwargs):
            captured["draft_path"] = draft_path
            return {"ok": True, "manifest_written": True, "manifest_path": "x"}

        monkeypatch.setattr(engine, "produce_first_post", fake_produce)
        explicit = tmp_path / "some-draft.json"
        rc = engine.main([str(explicit)])
        assert rc == 0
        assert captured["draft_path"] == explicit
        out = json.loads(capsys.readouterr().out)
        assert out["ok"] is True

    def test_main_with_no_args_defaults_to_the_real_repo_draft_path(self, monkeypatch, capsys):
        # Verifies CLI wiring only (via a stub) -- does not actually render,
        # so this never writes into the real repo as a side effect.
        captured = {}

        def fake_produce(draft_path, **kwargs):
            captured["draft_path"] = draft_path
            return {"ok": False, "reason": "qc_failed", "manifest_written": False}

        monkeypatch.setattr(engine, "produce_first_post", fake_produce)
        rc = engine.main([])
        assert rc == 1
        assert captured["draft_path"] == ROOT / "instagram" / "production" / "drafts" / "IG-DRAFT-001.json"
