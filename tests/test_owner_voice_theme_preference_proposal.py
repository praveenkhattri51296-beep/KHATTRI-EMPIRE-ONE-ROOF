from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LOCK_PATH = ROOT / "config" / "owner-voice-theme-preferences.json"


def _lock() -> dict:
    return json.loads(LOCK_PATH.read_text(encoding="utf-8"))


def test_voice_theme_lock_stays_pending_until_explicit_owner_approval() -> None:
    lock = _lock()
    assert lock["approval_state"] == "PENDING_OWNER_APPROVAL"
    assert lock["owner_approval"]["approved"] is False
    assert lock["owner_approval"]["approved_by"] is None
    assert lock["owner_approval"]["approval_digest"] is None
    assert lock["automation_proposal"]["effective_auto_heal_enabled_now"] is False
    assert lock["automation_proposal"]["effective_auto_publish_enabled_now"] is False
    assert lock["automation_proposal"]["publishing_authorized_now"] is False


def test_rejected_voice_ids_are_never_proposed_as_channel_candidates() -> None:
    lock = _lock()
    rejected = set(lock["rejected_voice_ids"])
    assert rejected == {f"voice-{number:02d}" for number in range(6, 12)}
    for channel in lock["channels"].values():
        voice = channel["voice"]
        assert voice["owner_approved_voice_id"] is None
        candidates = [
            voice["proposed_voice_id_for_owner_review"],
            *voice["alternative_voice_ids_for_owner_review"],
        ]
        assert not rejected.intersection(candidates)


def test_requested_channels_have_distinct_typography_layout_and_motion() -> None:
    channels = _lock()["channels"]
    signatures = [channels[name]["visual_signature"] for name in ("CH1", "CH3", "Instagram")]
    for field in ("typography", "layout", "motion"):
        assert len({row[field] for row in signatures}) == 3, field
    assert {row["signature"] for row in signatures} == {
        "DARK_PSYCHOLOGY_NOIR_EDITORIAL",
        "INVESTIGATIVE_EVIDENCE_DESK",
        "CYBER_GOLD_NEURAL_EDITORIAL",
    }


def test_side_by_side_preview_is_a_nonproduction_design_artifact(tmp_path: Path) -> None:
    pytest.importorskip("PIL")
    from PIL import Image
    from scripts import render_owner_voice_theme_preview as preview

    output = tmp_path / "preview.png"
    result = preview.render(LOCK_PATH, output)
    assert result["ok"] is True
    assert result["lock_digest"]
    assert output.is_file()
    with Image.open(output) as image:
        assert image.size == (preview.W, preview.H)
        assert image.format == "PNG"
