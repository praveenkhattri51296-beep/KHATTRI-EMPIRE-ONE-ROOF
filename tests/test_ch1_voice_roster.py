"""CH1 voice roster lock tests.

The owner asked for VOICE A/B/C plus the heavy bass bed to be wired and
active.  These tests hold the wiring to real evidence instead of a promise:
every layer must resolve to an asset the owner already selected, and the
primary narration layer must still be the single approved provider id in
config/owner-voice-theme-preferences.json.

Nothing here can invent a voice.  If any file drifts, these fail closed.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ROSTER_PATH = ROOT / "config" / "ch1-voice-roster.json"
PREFS_PATH = ROOT / "config" / "owner-voice-theme-preferences.json"
ASSETS_PATH = ROOT / "config" / "ch1-selected-assets.json"
CREW_PATH = ROOT / "config" / "empire-full-channel-crew-matrix.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def roster() -> dict:
    assert ROSTER_PATH.is_file(), "config/ch1-voice-roster.json is required"
    return _load(ROSTER_PATH)


@pytest.fixture(scope="module")
def prefs() -> dict:
    return _load(PREFS_PATH)


@pytest.fixture(scope="module")
def assets() -> dict:
    return {a["key"]: a for a in _load(ASSETS_PATH)["assets"]}


def test_roster_has_all_four_owner_requested_layers(roster: dict) -> None:
    keys = [l["key"] for l in roster["layers"]]
    assert keys == ["voice_a_deep", "voice_b_dark", "voice_c_cinema", "heavy_bass_bed"]
    assert [l["label"] for l in roster["layers"]] == ["Deep", "Dark", "Cinema", "Heavy"]
    assert all(l["enabled"] is True for l in roster["layers"])


def test_primary_narration_matches_the_owner_approved_provider(roster: dict, prefs: dict) -> None:
    primary = [l for l in roster["layers"] if l["role"] == "primary_narration"]
    assert len(primary) == 1
    ch1_voice = prefs["channels"]["CH1"]["voice"]
    assert ch1_voice["approval_state"] == "OWNER_APPROVED"
    assert primary[0]["approved_voice_id"] == ch1_voice["owner_approved_voice_id"]
    assert primary[0]["provider"] == "kokoro_onnx"
    assert primary[0]["provider_voice"] == "am_onyx"


def test_no_layer_references_a_rejected_voice(roster: dict, prefs: dict) -> None:
    rejected = set(prefs["rejected_voice_ids"])
    assert rejected, "the rejected-voice list must not silently empty out"
    for layer in roster["layers"]:
        recorded = str(layer.get("approved_voice_id") or "")
        assert recorded.split(":")[-1] not in rejected, layer["key"]
        assert layer["key"] not in rejected
        assert layer["provider"] not in rejected


def test_every_reference_layer_points_at_a_locked_owner_asset(roster: dict, assets: dict) -> None:
    for layer in roster["layers"]:
        evidence = layer.get("evidence") or {}
        for field in ("asset_key_video", "asset_key_voice"):
            if field in evidence:
                assert evidence[field] in assets, (layer["key"], field)


def test_voice_a_sha256_still_matches_the_locked_record(roster: dict, assets: dict) -> None:
    voice_a = next(l for l in roster["layers"] if l["key"] == "voice_a_deep")
    assert voice_a["evidence"]["voice_sha256"] == assets["A_voice"]["sha256"]


def test_heavy_bed_is_an_audio_bed_not_a_narration_voice(roster: dict) -> None:
    heavy = next(l for l in roster["layers"] if l["key"] == "heavy_bass_bed")
    assert heavy["role"] == "audio_bed_not_narration"
    assert heavy["provider"] == "ffmpeg_lavfi_sine_bed"


def test_heavy_bed_matches_the_real_assembler_implementation(roster: dict) -> None:
    heavy = next(l for l in roster["layers"] if l["key"] == "heavy_bass_bed")
    source = (ROOT / "scripts" / "ch1_video_assembler.py").read_text(encoding="utf-8")
    assert "aevalsrc" in source, "heavy bed must be the real ffmpeg lavfi bed"
    for hz in heavy["evidence"]["frequencies_hz"]:
        number = "55" if hz == 55.0 else ("82.41" if hz == 82.41 else "110")
        assert f"*sin(2*PI*{number}*t)" in source, f"missing {number}Hz in assembler"


def test_heavy_bed_agent_lane_resolves_in_the_crew_matrix(roster: dict) -> None:
    heavy = next(l for l in roster["layers"] if l["key"] == "heavy_bass_bed")
    crew = _load(CREW_PATH)
    ch1 = crew["channels"]["CH1"]
    lane = ch1["dedicated_micro_specialists"]["audio_and_binaural_sfx"]
    assert heavy["agent_lane"]["agent"] in lane


def test_reference_layers_are_never_synthesized(roster: dict) -> None:
    for layer in roster["layers"]:
        if layer["provider"] == "reference_only":
            assert layer["role"] == "alternate_narration"
            assert str(layer["approved_voice_id"]).startswith("reference:")


def test_invariants_block_automatic_voice_invention(roster: dict) -> None:
    inv = roster["invariants"]
    assert inv["never_pick_a_new_voice_automatically"] is True
    assert inv["render_fails_closed_on_provider_mismatch"] is True
    assert inv["reference_only_layers_are_not_synthesized"] is True
    assert inv["heavy_bed_is_not_a_narration_voice"] is True


# ---------------------------------------------------------------------------
# The roster is consumed by scripts/ch1_voiceover.py, not just stored. These
# prove the entry point fails closed on drift instead of quietly ignoring it.
# ---------------------------------------------------------------------------
from scripts import ch1_voiceover as _voiceover  # noqa: E402


def test_voiceover_loads_the_real_roster() -> None:
    roster = _voiceover.load_voice_roster(ROOT)
    assert _voiceover.roster_primary_voice_id(roster) == "kokoro_onnx:am_onyx"


def test_voiceover_rejects_a_missing_roster(tmp_path: Path) -> None:
    with pytest.raises(_voiceover.VoiceoverError) as exc:
        _voiceover.load_voice_roster(tmp_path)
    assert "voice_roster_unavailable" in str(exc.value)


def test_voiceover_rejects_a_roster_without_a_primary_layer(tmp_path: Path) -> None:
    cfg = tmp_path / "config"
    cfg.mkdir()
    doc = _load(ROSTER_PATH)
    for layer in doc["layers"]:
        if layer["role"] == "primary_narration":
            layer["role"] = "alternate_narration"
    (cfg / "ch1-voice-roster.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(_voiceover.VoiceoverError) as exc:
        _voiceover.load_voice_roster(tmp_path)
    assert "primary_narration" in str(exc.value)


def test_voiceover_rejects_two_primary_layers(tmp_path: Path) -> None:
    cfg = tmp_path / "config"
    cfg.mkdir()
    doc = _load(ROSTER_PATH)
    doc["layers"].append(dict(doc["layers"][0]))
    (cfg / "ch1-voice-roster.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(_voiceover.VoiceoverError) as exc:
        _voiceover.load_voice_roster(tmp_path)
    assert "primary_narration" in str(exc.value)


def test_voiceover_rejects_malformed_json(tmp_path: Path) -> None:
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "ch1-voice-roster.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(_voiceover.VoiceoverError) as exc:
        _voiceover.load_voice_roster(tmp_path)
    assert "voice_roster_invalid" in str(exc.value)


def test_voiceover_rejects_all_layers_disabled(tmp_path: Path) -> None:
    cfg = tmp_path / "config"
    cfg.mkdir()
    doc = _load(ROSTER_PATH)
    for layer in doc["layers"]:
        layer["enabled"] = False
    (cfg / "ch1-voice-roster.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(_voiceover.VoiceoverError) as exc:
        _voiceover.load_voice_roster(tmp_path)
    assert "no_enabled_layer" in str(exc.value)


def test_cli_blocks_when_roster_disagrees_with_the_master_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    doc = _load(ROSTER_PATH)
    for layer in doc["layers"]:
        if layer["role"] == "primary_narration":
            layer["approved_voice_id"] = "kokoro_onnx:am_michael"
    roster_path = tmp_path / "roster.json"
    roster_path.write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.setattr(_voiceover, "ROOT", tmp_path)
    monkeypatch.setattr(_voiceover, "VOICE_ROSTER_REL", Path("roster.json"))
    monkeypatch.setattr(
        _voiceover.voice_theme_heal, "approved_voice_id",
        lambda *a, **k: "kokoro_onnx:am_onyx",
    )
    code = _voiceover.main(["--text-file", str(tmp_path / "t.txt"), "--out", str(tmp_path / "o.mp3")])
    assert code == 1
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert payload["reason"] == "voice_roster_blocked:master_lock_disagrees"
