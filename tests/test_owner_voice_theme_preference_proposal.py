from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LOCK_PATH = ROOT / "config" / "owner-voice-theme-preferences.json"


def _lock() -> dict:
    return json.loads(LOCK_PATH.read_text(encoding="utf-8"))


def test_partial_owner_lock_is_bound_to_ch1_and_ch3_only() -> None:
    lock = _lock()
    assert lock["approval_state"] == "PARTIAL_OWNER_LOCK"
    assert lock["owner_approval"]["approved"] is True
    assert lock["owner_approval"]["approved_channels"] == ["CH1", "CH3"]
    assert lock["channels"]["CH1"]["voice"]["owner_approved_voice_id"] == "kokoro_onnx:am_onyx"
    assert lock["channels"]["CH3"]["voice"]["owner_approved_voice_id"] == "kokoro_onnx:am_michael"
    assert lock["channels"]["Instagram"]["voice"]["approval_state"] == "PENDING_OWNER_APPROVAL"
    assert lock["channels"]["Instagram"]["voice"]["owner_approved_voice_id"] is None

    automation = lock["automation_proposal"]
    assert automation["effective_auto_heal_enabled_now"] is False
    assert automation["effective_auto_publish_enabled_now"] is False
    assert automation["publishing_authorized_now"] is False
    assert automation["effective_auto_heal_channels_now"] == ["CH1", "CH3"]
    assert automation["effective_auto_publish_channels_now"] == ["CH1", "CH3"]
    assert automation["publishing_authorized_channels_now"] == ["CH1", "CH3"]


def test_rejected_voice_ids_are_never_proposed_as_channel_candidates() -> None:
    lock = _lock()
    rejected = set(lock["rejected_voice_ids"])
    assert rejected == {f"voice-{number:02d}" for number in range(6, 12)}
    for name, channel in lock["channels"].items():
        voice = channel["voice"]
        candidates = [
            voice["proposed_voice_id_for_owner_review"],
            *voice["alternative_voice_ids_for_owner_review"],
        ]
        assert not rejected.intersection(candidates)
        if name == "Instagram":
            assert voice["owner_approved_voice_id"] is None
        else:
            assert voice["owner_approved_voice_id"] not in rejected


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



CH1_LOCKED_TEXT = (
    "Pattern: You say no; someone asks for reasons; soon, you are defending a decision you "
    "already made. Example: You say, 'I cannot take that on.' They ask why, and you offer your "
    "calendar, workload, even an apology. Notice how your boundary becomes a debate. Rule: State "
    "your limit once, then name the next action you control. Your explanation is not the "
    "boundary; your follow-through is. Next: When an apology quietly changes the subject. "
    "#darkpsychology"
)


def test_ch1_verbatim_owner_script_is_locked_and_hash_bound() -> None:
    """Item 2b proof: the verbatim 74-word draft is locked, hash-bound and digest-bound."""
    import hashlib
    import sys

    sys.path.insert(0, str(ROOT))
    from scripts import owner_voice_theme_heal as heal

    lock = _lock()
    voice = lock["channels"]["CH1"]["voice"]
    assert voice["owner_approved_voice_id"] == "kokoro_onnx:am_onyx"
    script = voice["approved_script_lock"]
    assert script["schema"] == "OWNER_APPROVED_CH1_VOICE_SCRIPT_V1"
    assert script["approval_state"] == "OWNER_APPROVED"
    assert script["text"] == CH1_LOCKED_TEXT
    assert script["word_count"] == len(script["text"].split()) == 74

    signature = script["signature"]
    assert signature["voice_id"] == "kokoro_onnx:am_onyx"
    assert signature["script_sha256"] == hashlib.sha256(script["text"].encode()).hexdigest()
    assert signature["delivery"] == "calm-heavy zero-hype"
    assert signature["point_of_view"] == "second person"
    assert signature["pace_words_per_30_seconds"] == 75
    assert signature["hashtags"] == ["#darkpsychology"]
    assert signature["caption_duration_seconds"] == {"minimum": 30, "maximum": 35}
    assert "no fearbait" in signature["content_constraints"]

    # Structure required by the owner order.
    for marker in ("Pattern:", "Example:", "Rule:", "Next:"):
        assert marker in script["text"], marker
    assert "Your explanation is not the boundary; your follow-through is." in script["text"]

    # The recorded approval digest must still match the lock it approves.
    assert lock["owner_approval"]["approval_digest"] == heal.preference_digest(lock) == (
        "a71bbe41ef199479334063c0d7a11c75c4ec10c2bb4fdb87f8a1ec8c12d10e46"
    )


def test_locked_ch1_text_still_fails_the_fearbait_screen() -> None:
    lowered = CH1_LOCKED_TEXT.lower()
    for fearbait in ("you will die", "danger", "kill", "destroy", "secret they hide"):
        assert fearbait not in lowered, fearbait
