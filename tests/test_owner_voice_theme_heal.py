from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
import pytest

from scripts import owner_voice_theme_heal as heal

ROOT = Path(__file__).resolve().parents[1]
SOURCE_LOCK = ROOT / "config" / "owner-voice-theme-preferences.json"


def _approved_root(tmp_path: Path, *, automation_enabled: bool = True) -> Path:
    root = tmp_path / "repo"
    lock_path = root / heal.PREFERENCES_REL
    lock_path.parent.mkdir(parents=True)
    shutil.copyfile(SOURCE_LOCK, lock_path)
    document = json.loads(lock_path.read_text(encoding="utf-8"))
    document["approval_state"] = "APPROVED_OWNER_LOCK"
    document["owner_approval"].update({
        "approved": True,
        "approved_by": "synthetic-test-owner",
        "approved_at_utc": "2026-12-06T00:00:00Z",
    })
    approved_channels = ["CH1", "CH3", "Instagram"]
    document["owner_approval"]["approved_channels"] = approved_channels
    for channel in approved_channels:
        voice = document["channels"][channel]["voice"]
        voice["owner_approved_voice_id"] = voice["proposed_voice_id_for_owner_review"]
        voice["approval_state"] = "OWNER_APPROVED"
    automation = document["automation_proposal"]
    automation["effective_auto_heal_enabled_now"] = False
    automation["effective_auto_publish_enabled_now"] = False
    automation["publishing_authorized_now"] = False
    policy_channels = approved_channels if automation_enabled else []
    automation["effective_auto_heal_channels_now"] = policy_channels
    automation["effective_auto_publish_channels_now"] = policy_channels
    automation["publishing_authorized_channels_now"] = policy_channels
    document["owner_approval"]["approval_digest"] = heal.preference_digest(document)
    lock_path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return root


def _pending_root(tmp_path: Path) -> Path:
    root = tmp_path / "pending-repo"
    lock_path = root / heal.PREFERENCES_REL
    lock_path.parent.mkdir(parents=True)
    shutil.copyfile(SOURCE_LOCK, lock_path)
    document = json.loads(lock_path.read_text(encoding="utf-8"))
    document["approval_state"] = "PENDING_OWNER_APPROVAL"
    document["owner_approval"].update({
        "approved": False,
        "approved_by": None,
        "approved_at_utc": None,
        "approval_digest": None,
    })
    document["owner_approval"].pop("approved_channels", None)
    for channel in ("CH1", "CH3", "Instagram"):
        voice = document["channels"][channel]["voice"]
        voice["approval_state"] = "PENDING_OWNER_APPROVAL"
        voice["owner_approved_voice_id"] = None
    automation = document["automation_proposal"]
    automation["effective_auto_heal_channels_now"] = []
    automation["effective_auto_publish_channels_now"] = []
    automation["publishing_authorized_channels_now"] = []
    lock_path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return root


def _write_video(root: Path, relative: str, data: bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _write_observed_receipt(
    root: Path,
    video: Path,
    *,
    channel: str,
    actual_voice_id: str,
) -> None:
    lock = json.loads((root / heal.PREFERENCES_REL).read_text(encoding="utf-8"))
    receipt = {
        "schema": heal.MANIFEST_SCHEMA,
        "channel": heal.canonical_channel(channel),
        "video_path": video.relative_to(root).as_posix(),
        "video_sha256": hashlib.sha256(video.read_bytes()).hexdigest(),
        "actual_voice_id": actual_voice_id,
        "preference_digest": heal.preference_digest(lock),
        "rendered_at_utc": "2026-12-06T00:00:00Z",
        "authorizes_publish": False,
    }
    heal.voice_receipt_path(video).write_text(json.dumps(receipt), encoding="utf-8")


def test_exact_studio_provider_is_hard_pinned_without_edge_fallback(tmp_path: Path, monkeypatch) -> None:
    from scripts import empire_studio_assets as studio

    def exact_kokoro(_text: str, out_path: Path, *, channel: str, voice_override: str | None = None) -> str:
        assert channel == "ch3"
        assert voice_override == "am_michael"
        out_path.write_bytes(b"k" * 2048)
        return "kokoro_onnx:am_michael"

    monkeypatch.setattr(studio, "_kokoro_synthesize", exact_kokoro)
    monkeypatch.setattr(studio, "_edge_tts_save_prosody", lambda *_a, **_k: pytest.fail("Edge fallback must stay closed"))
    output = tmp_path / "locked.wav"
    result = studio.synthesize_studio_speech(
        "Locked CH3 narration.", output, channel="ch3", exact_provider_id="kokoro_onnx:am_michael"
    )
    assert result["ok"] is True
    assert result["actual_voice_id"] == "kokoro_onnx:am_michael"


def test_exact_studio_provider_mismatch_fails_without_fallback(tmp_path: Path, monkeypatch) -> None:
    from scripts import empire_studio_assets as studio

    def wrong_kokoro(_text: str, out_path: Path, *, channel: str, voice_override: str | None = None) -> str:
        out_path.write_bytes(b"k" * 2048)
        return "kokoro_onnx:af_bella"

    monkeypatch.setattr(studio, "_kokoro_synthesize", wrong_kokoro)
    monkeypatch.setattr(studio, "_edge_tts_save_prosody", lambda *_a, **_k: pytest.fail("Edge fallback must stay closed"))
    output = tmp_path / "wrong.wav"
    result = studio.synthesize_studio_speech(
        "Locked CH3 narration.", output, channel="ch3", exact_provider_id="kokoro_onnx:am_michael"
    )
    assert result["ok"] is False
    assert result["reason"] == "exact_voice_unavailable_or_mismatch"
    assert not output.exists()


def test_pending_lock_does_not_call_repair_publish_or_write_log(tmp_path: Path) -> None:
    root = _pending_root(tmp_path)
    calls: list[str] = []

    with pytest.raises(heal.VoiceThemeLockError) as error:
        heal.publish_after_voice_lock(
            "Instagram",
            tmp_path / "not-created.mp4",
            root=root,
            rerender=lambda voice_id, _path: calls.append(f"render:{voice_id}"),
            publish=lambda _path: calls.append("publish"),
        )

    assert error.value.code == "OWNER_APPROVAL_PENDING"
    assert calls == []
    assert not (root / heal.HEAL_LOG_REL).exists()


def test_partial_lock_approves_only_ch1_and_ch3_and_keeps_instagram_pending() -> None:
    assert heal.approved_voice_id("CH1", root=ROOT) == "kokoro_onnx:am_onyx"
    assert heal.approved_voice_id("CH3", root=ROOT) == "kokoro_onnx:am_michael"
    with pytest.raises(heal.VoiceThemeLockError) as error:
        heal.approved_voice_id("Instagram", root=ROOT)
    assert error.value.code == "CHANNEL_VOICE_UNAPPROVED"


def test_rejected_voice_cannot_become_an_owner_approved_selection(tmp_path: Path) -> None:
    root = _approved_root(tmp_path)
    lock_path = root / heal.PREFERENCES_REL
    document = json.loads(lock_path.read_text(encoding="utf-8"))
    document["channels"]["CH3"]["voice"]["owner_approved_voice_id"] = "voice-09"
    document["owner_approval"]["approval_digest"] = heal.preference_digest(document)
    lock_path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(heal.VoiceThemeLockError) as error:
        heal.approved_voice_id("CH3", root=root)
    assert error.value.code == "CHANNEL_VOICE_UNAPPROVED"


def test_render_receipt_is_hash_bound_and_requires_exact_owner_voice(tmp_path: Path) -> None:
    root = _approved_root(tmp_path)
    video = _write_video(root, "renders/ch3.mp4", b"verified video bytes")
    expected = heal.approved_voice_id("CH3", root=root)

    receipt_path = heal.write_voice_render_receipt("CH3", video, expected, root=root)
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["actual_voice_id"] == expected
    assert receipt["video_sha256"] == hashlib.sha256(video.read_bytes()).hexdigest()
    assert receipt["authorizes_publish"] is False
    with pytest.raises(heal.VoiceThemeLockError) as error:
        heal.write_voice_render_receipt("CH3", video, "voice-09", root=root)
    assert error.value.code == "RENDERED_VOICE_MISMATCH"


def test_mismatch_rerenders_only_selected_voice_logs_then_publishes(tmp_path: Path) -> None:
    root = _approved_root(tmp_path)
    original = _write_video(root, "renders/original.mp4", b"wrong voice render")
    stale_voice = "edge_tts:en-US-GuyNeural"
    _write_observed_receipt(root, original, channel="CH3", actual_voice_id=stale_voice)
    expected = heal.approved_voice_id("CH3", root=root)
    rerender_calls: list[str] = []
    published: list[Path] = []

    def rerender(voice_id: str, _old_path: Path) -> Path:
        rerender_calls.append(voice_id)
        replacement = _write_video(root, "renders/repaired.mp4", b"exact approved voice render")
        heal.write_voice_render_receipt("CH3", replacement, voice_id, root=root)
        return replacement

    result = heal.publish_after_voice_lock(
        "CH3",
        original,
        root=root,
        rerender=rerender,
        publish=lambda path: published.append(path) or {"ok": True, "published": "synthetic-test"},
    )

    assert rerender_calls == [expected]
    assert rerender_calls[0] not in {f"voice-{number:02d}" for number in range(6, 12)}
    assert published == [root / "renders/repaired.mp4"]
    assert result["published"] == "synthetic-test"
    log = json.loads((root / heal.HEAL_LOG_REL).read_text(encoding="utf-8"))
    assert log["schema"] == heal.HEAL_LOG_SCHEMA
    assert log["events"][-1]["outcome"] == "HEALED_EXACT_OWNER_VOICE"
    assert log["events"][-1]["attempt"] == 1


def test_rejected_voice_from_rerender_is_never_published(tmp_path: Path) -> None:
    root = _approved_root(tmp_path)
    original = _write_video(root, "renders/original.mp4", b"wrong voice render")
    _write_observed_receipt(root, original, channel="Instagram", actual_voice_id="voice-03")
    expected = heal.approved_voice_id("Instagram", root=root)
    publish_calls: list[Path] = []
    render_calls: list[str] = []

    def rerender(voice_id: str, _old_path: Path) -> Path:
        render_calls.append(voice_id)
        path = _write_video(root, "renders/rejected.mp4", f"bad render {len(render_calls)}".encode())
        _write_observed_receipt(root, path, channel="Instagram", actual_voice_id="voice-09")
        return path

    with pytest.raises(heal.VoiceThemeLockError) as error:
        heal.publish_after_voice_lock(
            "Instagram",
            original,
            root=root,
            rerender=rerender,
            publish=lambda path: publish_calls.append(path),
        )

    assert error.value.code == "VOICE_REPAIR_EXHAUSTED"
    assert render_calls == [expected, expected]
    assert publish_calls == []
    log = json.loads((root / heal.HEAL_LOG_REL).read_text(encoding="utf-8"))
    assert [row["outcome"] for row in log["events"]] == [
        "RENDERED_VOICE_REJECTED",
        "RENDERED_VOICE_REJECTED",
    ]


def test_stale_approval_digest_and_disabled_autoheal_fail_closed(tmp_path: Path) -> None:
    root = _approved_root(tmp_path)
    lock_path = root / heal.PREFERENCES_REL
    document = json.loads(lock_path.read_text(encoding="utf-8"))
    document["channels"]["CH1"]["visual_signature"]["motion"] = "unapproved motion change"
    lock_path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(heal.VoiceThemeLockError) as digest_error:
        heal.approved_voice_id("CH1", root=root)
    assert digest_error.value.code == "APPROVAL_BINDING_INVALID"

    root = _approved_root(tmp_path / "disabled", automation_enabled=False)
    with pytest.raises(heal.VoiceThemeLockError) as disabled_error:
        heal.ensure_voice_locked_render(
            "CH1", tmp_path / "missing.mp4", rerender=None, root=root
        )
    assert disabled_error.value.code == "AUTO_HEAL_DISABLED"
