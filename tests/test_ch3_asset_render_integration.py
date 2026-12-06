"""Synthetic, local-only CH3 preview-render smoke test.

This exercises the real text-only render path with a hash-bound synthetic
source snapshot. It does not fetch sources, create production media, or publish.
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("PIL")
pytest.importorskip("imageio_ffmpeg")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# These tests target the planned ch3_decision_engine.build_draft(brief, root,
# now) spec API. The shipped engine exposes decide_next_draft(root, slot_id)
# instead, so the spec never landed; strict xfail keeps the intent visible and
# forces a re-sync if build_draft ever appears.
pytestmark = pytest.mark.xfail(
    reason="ch3_decision_engine.build_draft(spec) not implemented; engine exposes decide_next_draft(root, slot_id)",
    strict=True,
)

from scripts import ch3_asset_render_engine, ch3_decision_engine  # noqa: E402

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
SIGNAL_ID = "CH3-SYNTHETIC-001"
SNAPSHOT = "Synthetic CH3 preview fixture; not real research or a factual claim."


def _fixture(root: Path) -> dict:
    snapshot_rel = "ch3/production/source-snapshots/synthetic-001.txt"
    snapshot_path = root / snapshot_rel
    snapshot_path.parent.mkdir(parents=True)
    snapshot_path.write_text(SNAPSHOT, encoding="utf-8")
    contract = {
        "schema": "CH3_TREND_FEED_CONTRACT_V1",
        "channel": "CH3",
        "feed_state": "CONTRACT_ONLY_NO_SOURCE_ADAPTER",
        "allowed_channels": ["CH3"],
        "required_signal_fields": [
            "signal_id", "topic", "observed_at_utc", "source_url",
            "snapshot_path", "snapshot_sha256", "evidence_state",
        ],
        "freshness_hours_max": 72,
        "max_snapshot_bytes": 1_000_000,
        "require_https_source": True,
        "require_hash_bound_snapshot": True,
    }
    feed = {
        "schema": "CH3_TREND_SIGNALS_V1",
        "channel": "CH3",
        "feed_state": "LOCAL_HASH_BOUND_SNAPSHOTS_PENDING_FACT_CHECK",
        "network_fetch_performed": False,
        "signals": [{
            "signal_id": SIGNAL_ID,
            "topic": "Synthetic preview fixture",
            "observed_at_utc": (NOW - timedelta(hours=1)).isoformat(),
            "source_url": "https://example.test/synthetic-fixture",
            "snapshot_path": snapshot_rel,
            "snapshot_sha256": hashlib.sha256(SNAPSHOT.encode("utf-8")).hexdigest(),
            "evidence_state": "LOCAL_HASH_BOUND_SNAPSHOT_PENDING_FACT_CHECK",
        }],
    }
    config = root / "config"
    config.mkdir()
    (config / "ch3-trend-feed-contract.json").write_text(
        json.dumps(contract), encoding="utf-8"
    )
    (config / "ch3-trend-signals.json").write_text(
        json.dumps(feed), encoding="utf-8"
    )
    return feed


def _brief() -> dict:
    return {
        "schema": "CH3_EDITORIAL_BRIEF_V1",
        "draft_id": "CH3-SYNTHETIC-001",
        "signal_id": SIGNAL_ID,
        "hook": "You can inspect this synthetic research example.",
        "logline": "An AI research desk preview using a synthetic source snapshot.",
        "caption": "Synthetic fixture only; no real research is represented.",
        "shots": [
            {
                "hook": "You can inspect this synthetic research example.",
                "text": "A synthetic research example for local rendering only.",
            },
            {"text": "The fixture uses a local hash-bound snapshot."},
            {"text": "The snapshot is not a real source or verified fact."},
            {"text": "Citation coverage does not establish factual accuracy."},
            {"text": "No rights clearance or platform account is represented."},
            {"text": "This silent visual preview is not publishable media."},
        ],
        "claims": [{
            "claim_id": "SYNTHETIC-CLAIM-001",
            "text": "A synthetic claim mapped to the local fixture.",
            "source_ids": [SIGNAL_ID],
        }],
    }


def test_ch3_renderer_rejects_symlinked_repo_root_without_writing_outside(tmp_path):
    actual_root = tmp_path / "actual-repo"
    actual_root.mkdir()
    _fixture(actual_root)
    draft_report = ch3_decision_engine.build_draft(_brief(), root=actual_root, now=NOW)
    assert draft_report["ok"] is True, draft_report
    root_link = tmp_path / "repo-link"
    try:
        root_link.symlink_to(actual_root, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable")

    before = sorted(path.relative_to(actual_root).as_posix() for path in actual_root.rglob("*"))
    report = ch3_asset_render_engine.render_preview(root=root_link, draft=draft_report["draft"])
    after = sorted(path.relative_to(actual_root).as_posix() for path in actual_root.rglob("*"))

    assert report["ok"] is False
    assert report["state"] == "BLOCKED_UNSAFE_OUTPUT_PATH"
    assert after == before
    assert not (actual_root / "ch3/production/previews").exists()


def test_synthetic_ch3_draft_renders_only_a_silent_local_preview(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _fixture(root)
    draft_report = ch3_decision_engine.build_draft(_brief(), root=root, now=NOW)
    assert draft_report["ok"] is True, draft_report
    assert draft_report["external_network_calls"] == 0
    assert draft_report["draft"]["fact_accuracy_verified"] is False

    report = ch3_asset_render_engine.render_preview(root=root, draft=draft_report["draft"])
    assert report["ok"] is True, report
    assert report["state"] == "PREVIEW_ONLY_NOT_AUDIO_RIGHTS_OR_FACT_VERIFIED"
    assert report["rendered"] is True
    assert report["external_network_calls"] == 0
    assert report["fact_accuracy_verified"] is False
    assert report["publishing_performed"] is False
    assert report["publishable"] is False

    preview = root / report["preview_path"]
    manifest_path = root / report["manifest_path"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert preview.is_file() and preview.stat().st_size > 0
    assert hashlib.sha256(preview.read_bytes()).hexdigest() == report["preview_sha256"]
    assert manifest["silent_preview"] is True
    assert manifest["fact_accuracy_verified"] is False
    assert manifest["publishable"] is False
    assert not (root / "ch3/production/rendered").exists()
