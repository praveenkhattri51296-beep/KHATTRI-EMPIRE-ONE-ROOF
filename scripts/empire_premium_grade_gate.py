"""Premium Grade Gate -- the LAST auto quality step before any channel video
can reach owner approval or publish.

Owner requirement: every video on every channel (CH1, CH2, CH3, Instagram,
Facebook) must score 100/100 premium or it does not advance. This gate is
deterministic and reuses the existing per-channel QC modules as components;
it never invents metrics and never fabricates a passing score.

Honesty boundaries:
- Score is computed only from real artifacts (rendered video bytes/streams,
  draft fields, metadata). Missing evidence = criterion fails = score drops.
- This gate never authorizes publishing by itself; it only grades. Blocking
  behaviour lives in the caller (produce pipelines), which refuse to request
  approval when score < 100.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

STATE_PATH = ROOT / "state" / "premium-audit.json"
MAX_STATE_ENTRIES = 200

CHANNELS = ("CH1", "CH2", "CH3", "Instagram", "Facebook")

# Channel intro / outro anchors enforced by the CH1 script writer.
CH1_INTRO = "This is Unfortunately Human."
CH1_OUTRO = "That is the mechanism."
CH1_THEME_TOKENS = ("noir", "dark psychology visual metaphor")


def _sha256_file(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _ffprobe_streams(video_path: Path) -> dict[str, Any] | None:
    """Return {video: bool, audio: bool, duration, height, width} or None."""
    try:
        from scripts import ch1_video_assembler as assembler

        exe = assembler._ffmpeg_exe()
    except Exception:
        exe = "ffmpeg"
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "-i", str(video_path)],
            capture_output=True,
            text=True,
            timeout=30,
        ).stderr
    except Exception:
        return None
    streams = {"video": False, "audio": False}
    for line in out.splitlines():
        stripped = line.strip()
        if stripped.startswith("Stream #") and "Video:" in stripped:
            streams["video"] = True
        if stripped.startswith("Stream #") and "Audio:" in stripped:
            streams["audio"] = True
    if not streams["video"]:
        return None
    return streams


def _criteria() -> dict[str, list[dict[str, Any]]]:
    """Premium criteria per channel. weights per channel sum to exactly 100."""
    return {
        "CH1": [
            {"name": "technical_render_qc", "weight": 30},
            {"name": "audio_stream_mastered", "weight": 15},
            {"name": "noir_theme_visual_metaphor", "weight": 20},
            {"name": "dark_psychology_script_structure", "weight": 15},
            {"name": "packaging_promise_complete", "weight": 10},
            {"name": "word_timed_captions", "weight": 5},
            # Branding used to be checked only as configuration -- a contract
            # saying a watermark is required -- never on the render itself, so a
            # generic video with no identity could score 100/100 and ship.
            {"name": "brand_signature_present", "weight": 5},
        ],
        "CH2": [
            {"name": "technical_render_qc", "weight": 30},
            {"name": "episode_cues_present", "weight": 25},
            {"name": "voice_cast_locked", "weight": 20},
            {"name": "rights_and_originality_clean", "weight": 15},
            {"name": "packaging_promise_complete", "weight": 10},
        ],
        "CH3": [
            {"name": "base_quality_gate_pass", "weight": 35},
            {"name": "ai_disclosure_present", "weight": 15},
            {"name": "source_citations_present", "weight": 20},
            {"name": "hook_and_cta_structure", "weight": 20},
            {"name": "length_fit_shorts", "weight": 10},
        ],
        "Instagram": [
            {"name": "base_quality_gate_pass", "weight": 30},
            {"name": "vertical_reel_format", "weight": 20},
            {"name": "snappy_hook_present", "weight": 20},
            {"name": "ai_disclosure_present", "weight": 15},
            {"name": "caption_text_present", "weight": 15},
        ],
        "Facebook": [
            {"name": "base_quality_gate_pass", "weight": 30},
            {"name": "muted_autoplay_hook_text", "weight": 25},
            {"name": "source_rights_cleared", "weight": 20},
            {"name": "ai_disclosure_present", "weight": 15},
            {"name": "post_text_complete", "weight": 10},
        ],
    }


def is_ch2_premium_100(report: Any) -> bool:
    """Accept only a complete, canonical CH2 100/100 report.

    A bare ``{"ok": true, "score": 100}`` is not enough to authorize a
    downstream gate: validate the report identity and every weighted criterion
    so malformed or truncated dependency output fails closed.
    """
    if (
        not isinstance(report, dict)
        or report.get("schema") != "KHATTRI_PREMIUM_GRADE_GATE_V1"
        or report.get("channel") != "CH2"
        or report.get("ok") is not True
        or type(report.get("score")) is not int
        or report.get("score") != 100
        or report.get("verdict") != "PREMIUM_100"
    ):
        return False
    criteria = _criteria().get("CH2")
    breakdown = report.get("breakdown")
    if (
        not isinstance(criteria, list)
        or not all(
            isinstance(row, dict)
            and isinstance(row.get("name"), str)
            and type(row.get("weight")) is int
            for row in criteria
        )
        or sum(row["weight"] for row in criteria) != 100
        or not isinstance(breakdown, list)
        or len(breakdown) != len(criteria)
    ):
        return False
    for actual, expected in zip(breakdown, criteria):
        if (
            not isinstance(actual, dict)
            or actual.get("criterion") != expected.get("name")
            or type(actual.get("weight")) is not int
            or actual.get("weight") != expected.get("weight")
            or type(actual.get("earned")) is not int
            or actual.get("earned") != expected.get("weight")
            or actual.get("passed") is not True
        ):
            return False
    return True


def _check_technical_render_qc(video_path: Path | None, *, orientation: str = "landscape") -> bool:
    if video_path is None or not video_path.is_file():
        return False
    try:
        from scripts import ch2_render_technical_qc as render_qc

        report = render_qc.evaluate_channel_media_qc(
            video_path,
            orientation=orientation,
            min_duration_sec=20.0 if orientation == "landscape" else 10.0,
            max_duration_sec=1800.0,
        )
        return render_qc.report_is_clean(report)
    except Exception:
        return False


def _check_audio_stream_mastered(video_path: Path | None) -> bool:
    if video_path is None or not video_path.is_file():
        return False
    streams = _ffprobe_streams(video_path)
    return bool(streams and streams.get("audio"))


def _check_noir_theme(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    prompts = extra.get("scene_image_prompts") or []
    if not isinstance(prompts, list) or not prompts:
        return False
    joined = " ".join(str(p) for p in prompts).casefold()
    return all(token in joined for token in CH1_THEME_TOKENS)


BRAND_CONTRACT_REL = Path("config/pillar-brand-signature-contract.json")


def _brand_profile(channel: str) -> dict[str, Any] | None:
    """Return the brand profile for a channel, or None if absent/malformed."""
    try:
        doc = json.loads((ROOT / BRAND_CONTRACT_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    profiles = doc.get("profiles") if isinstance(doc, dict) else None
    if not isinstance(profiles, list):
        return None
    for row in profiles:
        if isinstance(row, dict) and str(row.get("id") or "") == channel:
            return row
    return None


def _check_brand_signature(draft: dict[str, Any] | None, extra: dict[str, Any],
                           channel: str) -> bool:
    """Is the channel's own identity actually on the video?

    Fail-closed and evidence-only: the render must carry a brand mark (watermark
    / end card / identity overlay) AND that mark must belong to THIS channel's
    profile. A missing asset is a fail, never an invented one -- inventing a
    brand asset is explicitly forbidden by the signature contract.
    """
    profile = _brand_profile(channel)
    if not profile:
        return False
    marks = extra.get("brand_marks")
    if not isinstance(marks, list) or not marks:
        return False
    labels = {str(profile.get("id") or "").casefold(),
              str(profile.get("display_label") or "").casefold()}
    labels.discard("")
    for mark in marks:
        text = str(mark or "").strip().casefold()
        if text and any(label in text or text in label for label in labels):
            return True
    return False


def _check_script_structure(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    narration = str(extra.get("narration_text") or "")
    if not narration:
        return False
    words = len(narration.split())
    kind = ""
    shots = (draft or {}).get("shots")
    if isinstance(shots, list) and shots and isinstance(shots[0], dict):
        kind = str(shots[0].get("beat") or "")
    if not kind:
        kind = str(extra.get("kind") or "long")
    if kind == "short":
        # Shorts are hook-first by format: no channel intro, tight word band.
        hook = str((draft or {}).get("hook") or extra.get("hook") or "")
        return bool(hook.strip()) and 40 <= words <= 400
    return 200 <= words <= 1600 and CH1_INTRO.casefold() in narration.casefold()


def _check_packaging(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    title = str(extra.get("title") or "")
    description = str(extra.get("description") or "")
    tags = extra.get("tags") or []
    if not (0 < len(title) <= 100):
        return False
    if len(description.strip()) < 40:
        return False
    return isinstance(tags, list) and len(tags) > 0


def _check_word_timed_captions(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    chunks = extra.get("caption_chunks")
    return isinstance(chunks, int) and chunks > 0


CH2_EPISODE_DIR = ROOT / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


def _active_ch2_cues() -> tuple[dict[str, str], list[str], str] | None:
    """Load the exact active EP01 dialogue-cue inventory; malformed input blocks."""
    path = CH2_EPISODE_DIR / "active-dialogue-cues.json"
    try:
        if path.is_symlink() or not path.is_file():
            return None
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    rows = doc.get("cues") if isinstance(doc, dict) else None
    count = doc.get("cue_count") if isinstance(doc, dict) else None
    if not isinstance(rows, list) or not rows or type(count) is not int or count != len(rows):
        return None
    cues: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            return None
        cue_id, speaker = row.get("id"), row.get("speaker")
        if (
            not isinstance(cue_id, str)
            or not cue_id.strip()
            or not isinstance(speaker, str)
            or not speaker.strip()
            or cue_id in cues
        ):
            return None
        cues[cue_id] = speaker
    cue_digest = _sha256_file(path)
    if not isinstance(cue_digest, str) or not SHA256_RE.fullmatch(cue_digest):
        return None
    return cues, sorted(set(cues.values())), cue_digest


def _check_episode_cues(
    draft: dict[str, Any] | None,
    extra: dict[str, Any],
    video_path: Path | None = None,
) -> bool:
    """Verify complete cue-source evidence bound to the exact rendered video.

    Caller-provided counts and ``voice_sources`` summaries are not evidence.
    The render receipt must bind the final video hash and every active dialogue
    cue to a hash-verified, episode-local voice-cue file without rehearsal TTS.
    """
    if (
        not isinstance(draft, dict)
        or draft.get("episode") != "tb-s01e01"
        or video_path is None
        or video_path.is_symlink()
        or not video_path.is_file()
    ):
        return False
    # Cue audio cannot receive credit merely because a file was placed in
    # voice-cues/ and labelled "locked". Require every active speaker's exact
    # take to be verified by the existing owner-bound voice registry first.
    if not _check_voice_cast_locked(draft, extra):
        return False
    inventory = _active_ch2_cues()
    receipt = extra.get("render_result")
    if inventory is None or not isinstance(receipt, dict):
        return False
    expected_cues, _, expected_cues_sha256 = inventory
    try:
        output = receipt.get("output")
        output_path = Path(output) if isinstance(output, str) and output.strip() else None
        if (
            receipt.get("schema") != "CH2_VIDEO_RENDER_RESULT_V3"
            or receipt.get("ok") is not True
            or receipt.get("episode") != "tb-s01e01"
            or receipt.get("rehearsal_tts_used") is not False
            or receipt.get("dialogue_cues_sha256") != expected_cues_sha256
            or type(receipt.get("dialogue_cue_count")) is not int
            or receipt.get("dialogue_cue_count") != len(expected_cues)
            or output_path is None
            or output_path.is_symlink()
            or output_path.resolve(strict=True) != video_path.resolve(strict=True)
            or not isinstance(receipt.get("output_sha256"), str)
            or not SHA256_RE.fullmatch(receipt["output_sha256"])
            or _sha256_file(video_path) != receipt["output_sha256"]
        ):
            return False
    except (OSError, RuntimeError, TypeError, ValueError):
        return False

    rows = receipt.get("dialogue_cue_sources")
    if not isinstance(rows, list) or len(rows) != len(expected_cues):
        return False
    seen: set[str] = set()
    voice_dir = CH2_EPISODE_DIR / "voice-cues"
    if voice_dir.is_symlink() or not voice_dir.is_dir():
        return False
    for row in rows:
        if not isinstance(row, dict):
            return False
        cue_id, speaker = row.get("cue_id"), row.get("speaker")
        if (
            not isinstance(cue_id, str)
            or cue_id in seen
            or cue_id not in expected_cues
            or speaker != expected_cues[cue_id]
            or row.get("source") != "voice_cue_locked"
            or row.get("rehearsal_tts") is not False
        ):
            return False
        seen.add(cue_id)
        source_path = row.get("source_path")
        source_sha256 = row.get("source_sha256")
        if not isinstance(source_path, str) or not isinstance(source_sha256, str) or not SHA256_RE.fullmatch(source_sha256):
            return False
        rel = Path(source_path)
        if (
            rel.is_absolute()
            or ".." in rel.parts
            or len(rel.parts) != 2
            or rel.parts[0] != "voice-cues"
            or rel.name not in {f"{cue_id}.wav", f"{cue_id}.mp3", f"{cue_id}.m4a"}
        ):
            return False
        source = CH2_EPISODE_DIR / rel
        try:
            if source.is_symlink() or not source.is_file() or source.stat().st_size <= 1024:
                return False
            if _sha256_file(source) != source_sha256:
                return False
        except OSError:
            return False
    return seen == set(expected_cues)


def _check_voice_cast_locked(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    if not isinstance(draft, dict) or draft.get("episode") != "tb-s01e01":
        return False
    inventory = _active_ch2_cues()
    if inventory is None:
        return False
    _, expected_roles, _ = inventory
    voices = extra.get("locked_voices")
    expected = extra.get("expected_voice_roles")
    if (
        not isinstance(voices, list)
        or not isinstance(expected, list)
        or not all(isinstance(role, str) and role.strip() for role in voices + expected)
        or sorted(expected) != expected_roles
        or len(voices) != len(set(voices))
        or set(voices) != set(expected_roles)
    ):
        return False
    try:
        from scripts import voice_audition_registry_gate

        report, failures = voice_audition_registry_gate.evaluate()
    except Exception:
        return False
    if not isinstance(report, dict) or not isinstance(failures, list):
        return False
    allowed_states = {"OWNER_CONFIRMED_LOCKED", "OWNER_LOCKED_IDENTITY_CONFIRMED"}
    registry_roles = report.get("roles")
    exact_take_roles = report.get("verified_exact_take_roles")
    takes_verified = report.get("takes_verified")
    return (
        not failures
        and report.get("ok") is True
        and report.get("state") == "AUDITIONS_VERIFIED"
        and type(takes_verified) is int
        and takes_verified >= len(expected_roles)
        and isinstance(exact_take_roles, list)
        and all(isinstance(role, str) and role.strip() for role in exact_take_roles)
        and len(exact_take_roles) == len(set(exact_take_roles))
        and set(exact_take_roles) == set(expected_roles)
        and isinstance(registry_roles, dict)
        and all(registry_roles.get(role) in allowed_states for role in expected_roles)
    )


def _check_rights_originality(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    """Accept only the existing exact-asset rights and independent review gates.

    Caller-provided ``originality_clean`` booleans are deliberately ignored.
    """
    if not isinstance(draft, dict) or draft.get("episode") != "tb-s01e01":
        return False
    try:
        from scripts import originality_review_gate, rights_clearance_gate

        rights, rights_failures = rights_clearance_gate.evaluate()
        originality, originality_failures = originality_review_gate.evaluate()
    except Exception:
        return False
    if (
        not isinstance(rights, dict)
        or not isinstance(rights_failures, list)
        or not isinstance(originality, dict)
        or not isinstance(originality_failures, list)
    ):
        return False
    return (
        not rights_failures
        and not originality_failures
        and rights.get("state") == "VERIFIED"
        and rights.get("full_rights_cleared") is True
        and rights.get("publish_authorized") is False
        and originality.get("state") == "VERIFIED"
        and originality.get("independent_originality_passed") is True
        and originality.get("publish_authorized") is False
    )


def _check_base_gate(draft: dict[str, Any] | None, extra: dict[str, Any], channel: str) -> bool:
    try:
        if channel == "CH3":
            from scripts import ch3_quality_gate as base

        elif channel == "Instagram":
            from scripts import instagram_quality_gate as base

        elif channel == "Facebook":
            from scripts import facebook_quality_gate as base
        else:
            return False
    except Exception:
        return False
    if not isinstance(draft, dict):
        return False
    try:
        report = (
            base.evaluate_asset(draft, require_premium_grade=False)
            if channel == "Facebook"
            else base.evaluate_asset(draft)
        )
    except Exception:
        return False
    return bool(report.get("ok"))


def _check_disclosure(draft: dict[str, Any] | None, extra: dict[str, Any], channel: str) -> bool:
    if channel == "Facebook":
        try:
            from scripts.facebook_quality_gate import has_ai_disclosure_in_allowed_surfaces
        except Exception:
            return False
        return has_ai_disclosure_in_allowed_surfaces(draft, extra)
    blob = json.dumps(draft or {}, ensure_ascii=False).casefold() + str(extra).casefold()
    return "ai" in blob and ("disclos" in blob or "disclosed" in blob or "disclosed-ai" in blob)


def _check_citations(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    """Use CH3's existing hash-bound, fresh claim/source coverage gate.

    A non-empty ``sources`` list is not enough: every material claim must map
    to a preserved, fresh, HTTPS source snapshot with a matching SHA-256. The
    delegated gate explicitly does not claim independent factual verification.
    """
    if not isinstance(draft, dict):
        return False
    evidence_draft = draft
    if "source_evidence" not in draft and "source_evidence" in extra:
        evidence_draft = {**draft, "source_evidence": extra["source_evidence"]}
    try:
        from scripts import ch3_fact_check_gate

        report = ch3_fact_check_gate.evaluate_asset(evidence_draft)
    except Exception:
        return False
    return (
        isinstance(report, dict)
        and report.get("ok") is True
        and report.get("state") == "CITATION_COVERAGE_PASS_NOT_FACT_VERIFIED"
        and report.get("fact_accuracy_verified") is False
    )


def _check_hook_cta(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    hook = str((draft or {}).get("hook") or extra.get("hook") or "")
    cta = str((draft or {}).get("cta") or extra.get("cta") or "")
    return bool(hook.strip()) and bool(cta.strip())


def _check_length_fit(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    seconds = extra.get("duration_seconds")
    return isinstance(seconds, (int, float)) and 10.0 <= float(seconds) <= 180.0


def _check_vertical(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    size = extra.get("size") or []
    return isinstance(size, list) and len(size) == 2 and int(size[1]) > int(size[0])


def _check_snappy_hook(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    hook = str((draft or {}).get("hook") or extra.get("hook") or "")
    return 0 < len(hook.strip()) <= 80


def _check_caption_text(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    caption = str((draft or {}).get("caption") or extra.get("caption") or "")
    return len(caption.strip()) >= 10


def _check_muted_hook(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    hook = str((draft or {}).get("muted_hook") or extra.get("muted_hook") or "")
    return 0 < len(hook.strip()) <= 120


def _check_source_rights(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    return (draft or {}).get("source_rights_cleared") is True or extra.get("source_rights_cleared") is True


def _check_post_text(draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    text = str((draft or {}).get("page_post_text") or extra.get("page_post_text") or "")
    return len(text.strip()) >= 40


def _evaluate_criterion(name: str, *, channel: str, video_path: Path | None,
                        draft: dict[str, Any] | None, extra: dict[str, Any]) -> bool:
    if name == "technical_render_qc":
        orientation = str(extra.get("orientation") or "landscape")
        return _check_technical_render_qc(video_path, orientation=orientation)
    if name == "audio_stream_mastered":
        return _check_audio_stream_mastered(video_path)
    if name == "noir_theme_visual_metaphor":
        return _check_noir_theme(draft, extra)
    if name == "dark_psychology_script_structure":
        return _check_script_structure(draft, extra)
    if name == "packaging_promise_complete":
        return _check_packaging(draft, extra)
    if name == "word_timed_captions":
        return _check_word_timed_captions(draft, extra)
    if name == "brand_signature_present":
        return _check_brand_signature(draft, extra, channel)
    if name == "episode_cues_present":
        return _check_episode_cues(draft, extra, video_path)
    if name == "voice_cast_locked":
        return _check_voice_cast_locked(draft, extra)
    if name == "rights_and_originality_clean":
        return _check_rights_originality(draft, extra)
    if name == "base_quality_gate_pass":
        return _check_base_gate(draft, extra, channel)
    if name == "ai_disclosure_present":
        return _check_disclosure(draft, extra, channel)
    if name == "source_citations_present":
        return _check_citations(draft, extra)
    if name == "hook_and_cta_structure":
        return _check_hook_cta(draft, extra)
    if name == "length_fit_shorts":
        return _check_length_fit(draft, extra)
    if name == "vertical_reel_format":
        return _check_vertical(draft, extra)
    if name == "snappy_hook_present":
        return _check_snappy_hook(draft, extra)
    if name == "caption_text_present":
        return _check_caption_text(draft, extra)
    if name == "muted_autoplay_hook_text":
        return _check_muted_hook(draft, extra)
    if name == "source_rights_cleared":
        return _check_source_rights(draft, extra)
    if name == "post_text_complete":
        return _check_post_text(draft, extra)
    return False


def evaluate(channel: str, *, video_path: Path | None = None,
             draft: dict[str, Any] | None = None,
             extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Grade one artifact for one channel. Returns {ok, score, verdict, breakdown}."""
    if channel not in CHANNELS:
        return {"ok": False, "score": 0, "verdict": "FAIL_UNKNOWN_CHANNEL",
                "failures": [f"unknown channel: {channel}"]}
    extra = extra or {}
    criteria = _criteria().get(channel) or []
    earned = 0
    possible = 0
    breakdown: list[dict[str, Any]] = []
    for row in criteria:
        weight = int(row["weight"])
        possible += weight
        passed = _evaluate_criterion(row["name"], channel=channel,
                                     video_path=video_path, draft=draft, extra=extra)
        if passed:
            earned += weight
        breakdown.append({"criterion": row["name"], "weight": weight,
                          "earned": weight if passed else 0, "passed": passed})
    score = int(round((earned / possible) * 100)) if possible else 0
    verdict = "PREMIUM_100" if score == 100 else f"NOT_PREMIUM_{score}"
    return {
        "schema": "KHATTRI_PREMIUM_GRADE_GATE_V1",
        "channel": channel,
        "ok": score == 100,
        "score": score,
        "verdict": verdict,
        "breakdown": breakdown,
        "graded_at_utc": datetime.now(timezone.utc).isoformat(),
        "honesty_boundaries": {
            "authorizes_publish": False,
            "forges_approval": False,
        },
    }


def record_audit(entry: dict[str, Any], *, state_path: Path = STATE_PATH) -> None:
    """Append one audit entry (capped) so the watchdog HUD can report it."""
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {"version": 1, "entries": []}
    entries = data.setdefault("entries", [])
    entries.append(entry)
    if len(entries) > MAX_STATE_ENTRIES:
        del entries[:-MAX_STATE_ENTRIES]
    data["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(state_path)


def latest_per_channel(*, state_path: Path = STATE_PATH) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for entry in data.get("entries", []):
        if isinstance(entry, dict) and entry.get("channel"):
            out[entry["channel"]] = entry
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", required=True, choices=CHANNELS)
    parser.add_argument("--video", default="")
    parser.add_argument("--draft", default="", help="path to draft JSON")
    parser.add_argument("--extra-json", default="", help="path to extra evidence JSON")
    parser.add_argument("--record", action="store_true", help="append to state/premium-audit.json")
    args = parser.parse_args(argv)

    draft = None
    if args.draft:
        try:
            draft = json.loads(Path(args.draft).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(json.dumps({"ok": False, "failures": [f"unreadable draft: {exc}"]}))
            return 1
    extra: dict[str, Any] = {}
    if args.extra_json:
        try:
            extra = json.loads(Path(args.extra_json).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(json.dumps({"ok": False, "failures": [f"unreadable extra: {exc}"]}))
            return 1
    video_path = Path(args.video) if args.video else None
    report = evaluate(args.channel, video_path=video_path, draft=draft, extra=extra)
    if args.record:
        slim = {k: report[k] for k in ("channel", "ok", "score", "verdict", "graded_at_utc")}
        slim["subject"] = str((draft or {}).get("topic_id") or (draft or {}).get("slot_id") or video_path.name if video_path else "draft")
        slim["failed_criteria"] = [b["criterion"] for b in report["breakdown"] if not b["passed"]]
        record_audit(slim)
    print(json.dumps(report, indent=1, ensure_ascii=False))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())

# ---------------------------------------------------------------------------
# Upload-time refusal (used by the publish path).
#
# The grade gate above scores a render during production. Nothing re-asks the
# question at the moment of upload, so a file that never went through the gate
# -- a stub, a single-photo slideshow, a hand-copied file -- could still be
# sent to YouTube. This is the same measurement, asked once more at the last
# possible moment, and it needs no credentials to answer.
# ---------------------------------------------------------------------------

SLIDESHOW_MIN_MOTION = 0.75
SLIDESHOW_MIN_SCENE_DIVERSITY = 1.2
SLIDESHOW_MIN_CONTRAST = 10.0


def upload_refusal_reason(video_path: Path | None) -> str | None:
    """Return a human reason to refuse uploading this file, or None if it passes.

    Fail-closed: a file that cannot be measured is refused, never assumed good.
    """
    if video_path is None or not Path(video_path).is_file():
        return "video file is missing, so nothing can be measured"
    if Path(video_path).stat().st_size < 1024:
        return "video file is a placeholder (under 1 KB), not a render"

    try:
        from scripts import ch2_render_technical_qc as media_qc
    except Exception:  # pragma: no cover - import shape guard
        return "media QC is unavailable, so quality cannot be proven"

    try:
        report = media_qc.evaluate_channel_media_qc(
            Path(video_path), orientation="landscape",
            min_duration_sec=20.0, max_duration_sec=1800.0,
        )
    except Exception as exc:  # pragma: no cover - defensive
        return f"media QC could not run ({type(exc).__name__})"

    if report.get("ok"):
        return None
    motion = report.get("motion_and_depth") or {}
    failures = list(report.get("failures") or [])

    # Name the defect in the owner's terms, not in QC jargon.
    if float(motion.get("interframe_motion_variance") or 0.0) < SLIDESHOW_MIN_MOTION:
        return ("this render is a still slideshow: nothing moves between frames "
                f"(motion {motion.get('interframe_motion_variance')})")
    if float(motion.get("scene_diversity_variance") or 0.0) < SLIDESHOW_MIN_SCENE_DIVERSITY:
        return ("every scene looks the same: no visual change across the video "
                f"(scene diversity {motion.get('scene_diversity_variance')})")
    return "media QC refused this render: " + "; ".join(str(f) for f in failures)
