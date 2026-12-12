#!/usr/bin/env python3
"""Self-healing CH2 fresh-episode renderer + strict pre-Telegram quality gate.

Enforces all three owner directives end-to-end:
  1. Never loops sample previews when `ch2_autonomy_unlocked=true` and
     `sample_preview_loop_enabled=false`.
  2. Fail-closed duplicate SHA-256 / script ID / same base-image reuse check
     via `scripts/telegram_render_dedup.py` BEFORE Telegram delivery.
  3. Strict quality gate (`evaluate_strict_quality_gate`: lip-sync, motion/depth
     variance, resolution, audio loudness) with automatic fix & retry instead of
     sending low-quality video to Telegram.
  4. Existing CH2 premium grade gate must return exactly 100/100 before this
     runner marks a render ready or allows Telegram delivery.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_automated_animatic_qc as animatic_qc  # noqa: E402
from scripts import ch2_automated_table_read as table_read  # noqa: E402
from scripts import ch2_daily_autopilot as daily_autopilot  # noqa: E402
from scripts import ch2_neural_animate as neural_animate  # noqa: E402
from scripts import ch2_render_technical_qc as tech_qc  # noqa: E402
from scripts import ch2_video_assembler as assembler  # noqa: E402
from scripts import originality_review_gate  # noqa: E402
from scripts import platform_policy_review_gate  # noqa: E402
from scripts import rights_clearance_gate  # noqa: E402
from scripts import telegram_render_dedup as render_dedup  # noqa: E402
from scripts import voice_audition_registry_gate  # noqa: E402

DEFAULT_STATE_PATH = ROOT / "state" / "ch2-autopilot-state.json"
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


def _dedup_report_is_fresh(report: Any, *, video_path: Path | None = None) -> bool:
    """Accept only a complete unique-render report bound to the expected bytes."""
    if (
        not isinstance(report, dict)
        or report.get("schema") != "TELEGRAM_RENDER_DEDUP_V1"
        or report.get("ok") is not True
        or report.get("eligible") is not True
        or report.get("reason") != "unique_fresh_render"
    ):
        return False
    fingerprints = report.get("fingerprints")
    if (
        not isinstance(fingerprints, dict)
        or fingerprints.get("channel") != "ch2"
        or not isinstance(fingerprints.get("script_id"), str)
        or not fingerprints["script_id"].strip()
        or not isinstance(fingerprints.get("script_sha256"), str)
        or not SHA256_RE.fullmatch(fingerprints["script_sha256"])
        or not isinstance(fingerprints.get("base_assets_fingerprint"), str)
        or not SHA256_RE.fullmatch(fingerprints["base_assets_fingerprint"])
        or not isinstance(fingerprints.get("neural_upgrade_fingerprint"), str)
        or not SHA256_RE.fullmatch(fingerprints["neural_upgrade_fingerprint"])
        or not isinstance(fingerprints.get("base_asset_ids"), list)
        or not all(isinstance(item, str) for item in fingerprints["base_asset_ids"])
        or type(fingerprints.get("base_assets_count")) is not int
        or fingerprints["base_assets_count"] != len(fingerprints["base_asset_ids"])
        or type(fingerprints.get("neural_cues_count")) is not int
        or fingerprints["neural_cues_count"] < 0
        or type(fingerprints.get("voice_cues_count")) is not int
        or fingerprints["voice_cues_count"] < 0
    ):
        return False
    video_sha256 = fingerprints.get("video_sha256")
    if video_path is None:
        return video_sha256 == ""
    if not isinstance(video_sha256, str) or not SHA256_RE.fullmatch(video_sha256):
        return False
    try:
        return video_path.is_file() and render_dedup.sha256_file(video_path) == video_sha256
    except OSError:
        return False


def _failed_premium_criteria(report: Any) -> list[str]:
    """Summarize a rejected premium report without trusting its shape."""
    if not isinstance(report, dict) or not isinstance(report.get("breakdown"), list):
        return ["premium_report_invalid"]
    failed = [
        str(row.get("criterion", "unknown_criterion")) if isinstance(row, dict)
        else "premium_breakdown_row_invalid"
        for row in report["breakdown"]
        if not isinstance(row, dict) or row.get("passed") is not True
    ]
    if failed:
        return [str(item) for item in failed]
    score = report.get("score")
    if type(score) is int and score != 100:
        return [f"score_not_100:{score}"]
    return ["premium_report_not_canonical_100"]


def _report_reason(report: Any, fallback: str) -> str:
    """Extract a safe, printable reason from a possibly malformed report."""
    if isinstance(report, dict):
        reason = report.get("reason")
        if isinstance(reason, str) and reason.strip():
            return reason
    return fallback


def _apply_auto_fix(
    attempt: int,
    failures: list[str],
    video_path: Path,
    episode_dir: Path,
    *,
    engine: str,
    fps: int,
) -> tuple[bool, str, dict[str, Any]]:
    """Attempt deterministic self-healing for recoverable render defects."""
    ff = tech_qc._ffmpeg_bin()
    failure_text = " ".join(failures)

    # 1. Recoverable audio loudness defect -> normalize cleanly to -14 LUFS
    if ("audio_mean_too_quiet" in failure_text or "audio_peak_too_low" in failure_text) and ff and video_path.is_file():
        fixed = video_path.with_name(f"{video_path.stem}_autofix_aud.mp4")
        proc = subprocess.run(
            [
                ff,
                "-y",
                "-i",
                str(video_path),
                "-c:v",
                "copy",
                "-af",
                "loudnorm=I=-14:TP=-1.5:LRA=11",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                str(fixed),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and fixed.is_file() and fixed.stat().st_size > 1024:
            shutil.move(str(fixed), str(video_path))
            return True, "re_normalized_audio_loudnorm_-14lufs", {"engine": engine, "fps": fps}

    # 2. Recoverable resolution / low-motion defect -> re-render at 1080p with rig2d / higher fps
    if (
        "resolution_below_720p" in failure_text
        or "low_motion_variance" in failure_text
        or "low_scene_diversity" in failure_text
    ):
        next_engine = "rig2d"
        next_fps = max(24, fps + (6 if attempt >= 1 else 0))
        return True, f"re_render_1080p_{next_engine}_{next_fps}fps", {"engine": next_engine, "fps": next_fps}

    return False, "unrecoverable_without_new_assets_or_gpu_lipsync", {"engine": engine, "fps": fps}


EPISODES_BANK = ROOT / "toonbaazi" / "episodes.json"


def select_next_episode(
    *,
    bank_path: Path = EPISODES_BANK,
    episodes_root: Path | None = None,
    dedup_state_path: Path = render_dedup.DEFAULT_STATE_PATH,
) -> dict[str, Any]:
    """Pick the next episode that has not been built yet.

    The workflow used to pin ``tb-s01e01`` as a literal. That episode is already
    built, so the dedup gate correctly refused it on every run --
    ``blocked_before_render: true``, ``reason: duplicate_script_and_base_image_reuse``
    -- and because that refusal is a *safe* block the job returned 0. CH2 was
    green every day for five days and produced nothing, while eleven more
    episodes sat in the bank.

    The pin was the bug, not the gate. This asks the gate the question the gate
    can answer: for each episode in bank order, would this be eligible? The
    first one that is eligible wins. Nothing is force-rendered, no dedup rule is
    loosened, and if every episode is already built the answer is an honest
    "nothing left" rather than another silent re-render of the first one.

    Returns ``{"ok": True, "episode": "<slug>"}`` or
    ``{"ok": False, "reason": ..., "considered": [...]}``.
    """
    bank_path = Path(bank_path)
    try:
        bank = json.loads(bank_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"ok": False, "reason": "episode_bank_unreadable", "considered": []}
    jobs = bank.get("jobs") if isinstance(bank, dict) else None
    if not isinstance(jobs, list) or not jobs:
        return {"ok": False, "reason": "episode_bank_empty", "considered": []}

    root = Path(episodes_root) if episodes_root is not None else ROOT / "toonbaazi" / "production" / "episodes"
    considered: list[dict[str, Any]] = []
    for job in jobs:
        slug = job.get("slug") if isinstance(job, dict) else None
        if not isinstance(slug, str) or not slug:
            considered.append({"episode": None, "reason": "slug_missing"})
            continue
        ep_dir = root / slug
        if not ep_dir.is_dir():
            # The bank lists episodes whose render inputs were never created.
            # That is a real gap, and it is named rather than skipped silently.
            considered.append({"episode": slug, "reason": "episode_dir_missing"})
            continue
        try:
            verdict = render_dedup.check_render_eligibility(
                channel="ch2",
                episode_dir=ep_dir,
                state_path=dedup_state_path,
                record_blocked=False,
            )
        except Exception as exc:  # noqa: BLE001 - a broken episode must not stop the scan
            considered.append({"episode": slug, "reason": "dedup_error_" + type(exc).__name__})
            continue
        if _dedup_report_is_fresh(verdict):
            return {"ok": True, "episode": slug, "considered": considered}
        considered.append({
            "episode": slug,
            "reason": _report_reason(verdict, "not_eligible"),
        })

    return {
        "ok": False,
        "reason": "no_eligible_episode_in_bank",
        "considered": considered,
    }


def run_fresh_episode_with_quality_gate(
    *,
    episode: str = "tb-s01e01",
    out_mp4: Path,
    engine: str = "rig2d",
    fps: int = 24,
    max_retries: int = 2,
    require_neural_lipsync: bool = True,
    allow_same_base_reuse: bool = False,
    require_luxury: bool = True,
    state_path: Path = DEFAULT_STATE_PATH,
    dedup_state_path: Path = render_dedup.DEFAULT_STATE_PATH,
) -> dict[str, Any]:
    ep_dir = ROOT / "toonbaazi" / "production" / "episodes" / episode
    if not ep_dir.is_dir():
        return {"ok": False, "stage": "episode_lookup", "reason": f"episode_dir_missing:{ep_dir}"}

    # Check visual style lock
    style_lock_path = ROOT / "toonbaazi" / "visual-style-lock.json"
    style_locked = False
    if style_lock_path.is_file():
        try:
            style_locked = bool(json.loads(style_lock_path.read_text(encoding="utf-8")).get("visual_style_locked"))
        except Exception:
            style_locked = False

    # Pre-render duplicate script / same base-image reuse guard
    if not allow_same_base_reuse:
        pre_dedup = render_dedup.check_render_eligibility(
            channel="ch2",
            episode_dir=ep_dir,
            state_path=dedup_state_path,
        )
        if not _dedup_report_is_fresh(pre_dedup):
            dedup_report = pre_dedup if isinstance(pre_dedup, dict) else {
                "ok": False,
                "reason": "dedup_report_invalid_or_blocked",
            }
            report = {
                "schema": "CH2_QUALITY_GATE_RUNNER_V1",
                "ok": False,
                "blocked_before_render": True,
                "telegram_allowed": False,
                "stage": "render_dedup",
                "reason": _report_reason(pre_dedup, "dedup_report_invalid_or_blocked"),
                "visual_style_locked": style_locked,
                "dedup": dedup_report,
                "checked_at_utc": datetime.now(timezone.utc).isoformat(),
            }
            _persist_state(state_path, report)
            return report

    cur_engine = engine
    cur_fps = fps
    heal_actions: list[str] = []
    last_qc: dict[str, Any] = {}
    last_render: dict[str, Any] = {}

    for attempt in range(max_retries + 1):
        need_render = (attempt == 0) or bool(heal_actions and heal_actions[-1].startswith("re_render_"))
        if need_render:
            render_report = assembler.render_mp4(
                ep_dir,
                out_mp4,
                sample_clip=False,
                rehearsal_tts=False,
                engine=cur_engine,
                width=1920,
                height=1080,
                fps=cur_fps,
            )
            last_render = render_report if isinstance(render_report, dict) else {
                "ok": False,
                "reason": "renderer_report_invalid",
            }
            if last_render.get("ok") is not True:
                heal_actions.append(
                    f"render_failed_attempt_{attempt}:"
                    f"{_report_reason(last_render, 'render_failed')}"
                )
                continue

        qc_report = tech_qc.evaluate_strict_quality_gate(
            out_mp4,
            episode_dir=ep_dir,
            render_result=last_render,
            min_duration_sec=300.0,
            max_duration_sec=600.0,
            require_neural_lipsync=require_neural_lipsync,
        )
        last_qc = qc_report if isinstance(qc_report, dict) else {
            "ok": False,
            "failures": ["strict_quality_gate_report_invalid"],
        }
        # The strict gate answers "is this file technically sound". It is
        # satisfied by one photograph pushed slowly for five minutes -- the exact
        # video the owner called ghatiya. Grade the encoded episode on the
        # long-form luxury tier as well: distinct pictures, cut pace, graded
        # luminance/colour, and real audio dynamics. Measured, never inferred.
        if require_luxury and isinstance(last_qc, dict):
            luxury = tech_qc.evaluate_luxury_grade(
                out_mp4, min_shots=tech_qc.LUXURY_LONGFORM_MIN_DISTINCT_PICTURES,
                form="long_form",
            )
            last_qc = dict(last_qc)
            last_qc["luxury"] = luxury
            if luxury.get("ok") is False:
                last_qc["ok"] = False
                last_qc["failures"] = list(last_qc.get("failures") or []) + [
                    f"luxury:{reason}" for reason in luxury.get("failures") or []
                ]
            elif luxury.get("ok") is not True:
                last_qc["ok"] = False
                last_qc["failures"] = list(last_qc.get("failures") or []) + [
                    f"luxury_unmeasured:{luxury.get('reason')}"
                ]
        qc_failures = last_qc.get("failures")
        if not isinstance(qc_failures, list) or not all(isinstance(item, str) for item in qc_failures):
            last_qc = {
                "ok": False,
                "failures": ["strict_quality_gate_report_invalid"],
            }
        if last_qc.get("ok") is True and last_qc.get("failures") == []:
            post_dedup = (
                {"ok": True}
                if allow_same_base_reuse
                else render_dedup.check_render_eligibility(
                    channel="ch2",
                    video_path=out_mp4,
                    episode_dir=ep_dir,
                    state_path=dedup_state_path,
                )
            )
            if not allow_same_base_reuse and not _dedup_report_is_fresh(post_dedup, video_path=out_mp4):
                dedup_report = post_dedup if isinstance(post_dedup, dict) else {
                    "ok": False,
                    "reason": "dedup_report_invalid_or_blocked",
                }
                report = {
                    "schema": "CH2_QUALITY_GATE_RUNNER_V1",
                    "ok": False,
                    "telegram_allowed": False,
                    "stage": "post_render_dedup",
                    "reason": _report_reason(post_dedup, "dedup_report_invalid_or_blocked"),
                    "heal_actions": heal_actions,
                    "qc": last_qc,
                    "dedup": dedup_report,
                    "checked_at_utc": datetime.now(timezone.utc).isoformat(),
                }
                _persist_state(state_path, report)
                return report

            # The strict QC report hashes the final file after any in-place
            # audio repair. Bind the renderer's cue-source manifest to that
            # exact post-QC candidate before the premium gate evaluates it.
            render_receipt = dict(last_render) if isinstance(last_render, dict) else {}
            render_receipt["output"] = str(out_mp4)
            render_receipt["episode"] = episode
            render_receipt["output_sha256"] = last_qc.get("sha256")

            package_path = ep_dir / "active-selection.json"
            try:
                package = json.loads(package_path.read_text(encoding="utf-8"))
                metadata = daily_autopilot.metadata_builder.build_metadata(package)
                premium = daily_autopilot.evaluate_ch2_premium(
                    package_path,
                    out_mp4,
                    package,
                    metadata,
                    render_result=render_receipt,
                )
            except Exception:
                premium = daily_autopilot.premium_gate.evaluate(
                    "CH2", video_path=out_mp4, draft=None, extra={}
                )
            if not daily_autopilot.premium_gate.is_ch2_premium_100(premium):
                failed = _failed_premium_criteria(premium)
                report = {
                    "schema": "CH2_QUALITY_GATE_RUNNER_V1",
                    "ok": False,
                    "telegram_allowed": False,
                    "stage": "premium_gate",
                    "reason": f"CH2 premium score must be 100/100; failed={failed}",
                    "episode": episode,
                    "video": str(out_mp4),
                    "attempts": attempt + 1,
                    "heal_actions": heal_actions,
                    "visual_style_locked": style_locked,
                    "qc": last_qc,
                    "dedup": post_dedup,
                    "premium": premium,
                    "render_result": render_receipt,
                    "checked_at_utc": datetime.now(timezone.utc).isoformat(),
                }
                _persist_state(state_path, report)
                return report

            report = {
                "schema": "CH2_QUALITY_GATE_RUNNER_V1",
                "ok": True,
                "telegram_allowed": True,
                "stage": "qc_passed_ready",
                "episode": episode,
                "video": str(out_mp4),
                "attempts": attempt + 1,
                "heal_actions": heal_actions,
                "visual_style_locked": style_locked,
                "qc": last_qc,
                "premium": premium,
                "render_result": render_receipt,
                "checked_at_utc": datetime.now(timezone.utc).isoformat(),
            }
            _persist_state(state_path, report)
            return report

        if attempt < max_retries:
            fixed, action, nxt = _apply_auto_fix(
                attempt,
                list(last_qc.get("failures") or []),
                out_mp4,
                ep_dir,
                engine=cur_engine,
                fps=cur_fps,
            )
            heal_actions.append(action)
            if not fixed:
                break
            cur_engine = nxt["engine"]
            cur_fps = nxt["fps"]

    report = {
        "schema": "CH2_QUALITY_GATE_RUNNER_V1",
        "ok": False,
        "telegram_allowed": False,
        "stage": "strict_quality_gate_failed",
        "episode": episode,
        "attempts": len(heal_actions) + 1,
        "heal_actions": heal_actions,
        "visual_style_locked": style_locked,
        "failures": last_qc.get("failures") or [last_render.get("reason") or "render_failed"],
        "qc": last_qc,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    _persist_state(state_path, report)
    return report


def _d14_preflight(episode_dir: Path) -> dict[str, Any]:
    """Run the existing pre-render gates without manufacturing evidence.

    Deterministic table/blueprint checks are not treated as human listening or
    visual review. Rights, independent originality, current-policy, and exact
    voice-take gates must be VERIFIED before neural work or rendering starts.
    """
    reports: dict[str, Any] = {}
    blocked: list[str] = []

    style_path = ROOT / "toonbaazi" / "visual-style-lock.json"
    try:
        style_lock = json.loads(style_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        style_lock = {}
    style_ok = (
        isinstance(style_lock, dict)
        and style_lock.get("visual_style_locked") is True
        and style_lock.get("sample_preview_loop_enabled") is False
    )
    reports["visual_style_lock"] = {
        "ok": style_ok,
        "visual_style_locked": style_lock.get("visual_style_locked") if isinstance(style_lock, dict) else None,
        "sample_preview_loop_enabled": style_lock.get("sample_preview_loop_enabled") if isinstance(style_lock, dict) else None,
    }
    if not style_ok:
        blocked.append("visual_style_lock")

    try:
        reports["automated_animatic_qc"] = animatic_qc.evaluate_animatic_qc(episode_dir)
    except Exception:
        reports["automated_animatic_qc"] = {"ok": False, "verdict": "GATE_ERROR"}
    if reports["automated_animatic_qc"].get("ok") is not True:
        blocked.append("automated_animatic_qc")

    try:
        reports["automated_table_read"] = table_read.evaluate()
    except Exception:
        reports["automated_table_read"] = {"automated_table_read_passed": False, "state": "GATE_ERROR"}
    if reports["automated_table_read"].get("automated_table_read_passed") is not True:
        blocked.append("automated_table_read")

    try:
        voice_report, voice_failures = voice_audition_registry_gate.evaluate()
    except Exception:
        voice_report, voice_failures = {"ok": False, "state": "GATE_ERROR"}, ["gate_error"]
    reports["voice_exact_take"] = voice_report
    try:
        cue_doc = json.loads((episode_dir / "active-dialogue-cues.json").read_text(encoding="utf-8"))
        cue_rows = cue_doc.get("cues") if isinstance(cue_doc, dict) else None
        expected_roles = sorted({
            str(row.get("speaker")).strip().upper()
            for row in cue_rows or []
            if isinstance(row, dict) and isinstance(row.get("speaker"), str) and row["speaker"].strip()
        })
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError):
        expected_roles = []
    verified_roles = voice_report.get("verified_exact_take_roles") if isinstance(voice_report, dict) else None
    if (
        voice_failures
        or not expected_roles
        or not isinstance(voice_report, dict)
        or voice_report.get("ok") is not True
        or voice_report.get("state") != "AUDITIONS_VERIFIED"
        or not isinstance(verified_roles, list)
        or sorted(verified_roles) != expected_roles
    ):
        blocked.append("voice_exact_take_coverage")

    for name, evaluator in (
        ("rights_clearance", rights_clearance_gate.evaluate),
        ("originality_review", originality_review_gate.evaluate),
        ("platform_policy_review", platform_policy_review_gate.evaluate),
    ):
        try:
            report, failures = evaluator()
        except Exception:
            report, failures = {"ok": False, "state": "GATE_ERROR"}, ["gate_error"]
        reports[name] = report
        if failures or not isinstance(report, dict) or report.get("ok") is not True or report.get("state") != "VERIFIED":
            blocked.append(name)

    return {
        "schema": "CH2_D14_PREFLIGHT_V1",
        "ok": not blocked,
        "episode": episode_dir.name,
        "expected_voice_roles": expected_roles,
        "verified_voice_roles": verified_roles if isinstance(verified_roles, list) else [],
        "blocked_gates": blocked,
        "gates": reports,
        "boundaries": {
            "claims_human_table_read": False,
            "claims_human_animatic_review": False,
            "claims_rights_without_receipt": False,
            "authorizes_publish": False,
        },
    }


def run_d14_full_auto_pipeline(
    *,
    episode: str = "tb-s01e01",
    out_mp4: Path,
    render_engine: str = "auto",
    neural_engine: str = "flap2d",
    fps: int = 24,
    max_retries: int = 2,
    state_path: Path = DEFAULT_STATE_PATH,
    dedup_state_path: Path = render_dedup.DEFAULT_STATE_PATH,
) -> dict[str, Any]:
    """One-trigger CH2 render chain; every existing evidence/render gate stays on.

    The function is shared by the scheduled workflow and the Colab notebook.
    It never creates voice performances, falls back to rehearsal TTS, treats a
    blueprint check as perceptual review, or calls a publisher. The assembler
    owns the existing rig2d/Blender3D selection and viseme timing path.
    """
    base = {
        "schema": "CH2_D14_FULL_AUTO_PIPELINE_V1",
        "ok": False,
        "episode": episode,
        "publishing_enabled": False,
        "authorizes_publish": False,
        "publisher_invoked": False,
        "telegram_allowed": False,
    }
    if (
        not isinstance(episode, str)
        or not episode
        or episode != Path(episode).name
        or episode in {".", ".."}
        or "/" in episode
        or "\\" in episode
    ):
        return {**base, "stage": "episode_lookup", "reason": "unsafe_episode_id"}
    if episode != "tb-s01e01":
        return {**base, "stage": "episode_lookup", "reason": "existing_preflight_gates_are_ep01_scoped"}

    episodes_root = ROOT / "toonbaazi" / "production" / "episodes"
    episode_dir = episodes_root / episode
    try:
        if any(path.is_symlink() for path in (ROOT / "toonbaazi", ROOT / "toonbaazi" / "production", episodes_root, episode_dir)):
            return {**base, "stage": "episode_lookup", "reason": "symlinked_episode_path_blocked"}
        resolved_episode = episode_dir.resolve(strict=True)
        if not resolved_episode.is_dir() or not resolved_episode.is_relative_to(episodes_root.resolve(strict=True)):
            return {**base, "stage": "episode_lookup", "reason": "episode_dir_outside_expected_root"}
    except (OSError, RuntimeError, ValueError):
        return {**base, "stage": "episode_lookup", "reason": "episode_dir_missing_or_unsafe"}

    preflight = _d14_preflight(resolved_episode)
    if preflight.get("ok") is not True:
        return {
            **base,
            "stage": "pre_render_gates",
            "reason": "existing_pre_render_gate_pending_or_failed",
            "blocked_gates": preflight.get("blocked_gates", []),
            "preflight": preflight,
            "render_started": False,
            "neural_animation_started": False,
        }

    try:
        animation_plan = neural_animate.build_animation_plan(resolved_episode)
    except Exception:
        animation_plan = {"schema": "CH2_NEURAL_ANIMATION_PLAN_INVALID", "total_cues": 0, "cues": []}
    planned_cues = animation_plan.get("cues") if isinstance(animation_plan, dict) else None
    total_cues = animation_plan.get("total_cues") if isinstance(animation_plan, dict) else None
    ready_cues = animation_plan.get("ready_voice_cues") if isinstance(animation_plan, dict) else None
    if (
        type(total_cues) is not int
        or total_cues <= 0
        or type(ready_cues) is not int
        or ready_cues != total_cues
        or not isinstance(planned_cues, list)
        or len(planned_cues) != total_cues
        or any(not isinstance(row, dict) or row.get("keyframe_exists") is not True for row in planned_cues)
    ):
        return {
            **base,
            "stage": "neural_animation_preflight",
            "reason": "exact_voice_audio_or_keyframe_coverage_incomplete",
            "animation_plan": animation_plan,
            "preflight": preflight,
            "render_started": False,
            "neural_animation_started": False,
        }

    try:
        neural_result = neural_animate.animate_episode(
            resolved_episode,
            engine=neural_engine,
            plan_only=False,
            limit=0,
        )
    except Exception:
        neural_result = {"ok": False, "reason": "neural_animation_engine_error"}
    animated_count = neural_result.get("animated_count") if isinstance(neural_result, dict) else None
    if (
        not isinstance(neural_result, dict)
        or neural_result.get("ok") is not True
        or type(animated_count) is not int
        or animated_count != total_cues
        or neural_result.get("skipped_count", 0) != 0
    ):
        return {
            **base,
            "stage": "neural_animation",
            "reason": "neural_animation_incomplete_or_invalid",
            "animation_plan": animation_plan,
            "neural_animation": neural_result,
            "preflight": preflight,
            "render_started": False,
            "neural_animation_started": True,
        }

    render = run_fresh_episode_with_quality_gate(
        episode=episode,
        out_mp4=out_mp4,
        engine=render_engine,
        fps=fps,
        max_retries=max_retries,
        require_neural_lipsync=True,
        allow_same_base_reuse=False,
        require_luxury=True,
        state_path=state_path,
        dedup_state_path=dedup_state_path,
    )
    render_ok = isinstance(render, dict) and render.get("ok") is True
    render_stage = render.get("stage", "render_failed") if isinstance(render, dict) else "render_report_invalid"
    return {
        **base,
        "ok": render_ok,
        "stage": "render_candidate_ready" if render_ok else render_stage,
        "render_candidate_ready": render_ok,
        "render_result": render,
        "animation_plan": animation_plan,
        "neural_animation": neural_result,
        "preflight": preflight,
        "render_started": True,
        "neural_animation_started": True,
        "engine_chain": [
            "ch2_automated_animatic_qc",
            "ch2_automated_table_read",
            "voice_audition_registry_gate",
            "rights_clearance_gate",
            "originality_review_gate",
            "platform_policy_review_gate",
            "ch2_neural_animate",
            "viseme_timing_engine_via_neural_and_assembler",
            "ch2_video_assembler_with_rig2d_or_blender3d",
            "strict_render_qc_and_premium_100_gate",
            "measured_long_form_luxury_tier",
        ],
        "boundaries": {
            "claims_human_animatic_review": False,
            "claims_release_ready": False,
            "claims_publish": False,
            "authorizes_publish": False,
        },
    }


def _persist_state(state_path: Path, report: dict[str, Any]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(state_path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--episode", default="auto",
        help=(
            "Episode slug, or 'auto' to take the first eligible episode from "
            "toonbaazi/episodes.json. The default used to be a literal episode "
            "slug: once that episode was built the dedup gate refused it on every "
            "run, and because a safe block exits 0 the lane stayed green while "
            "producing nothing for five days. Selecting is the honest default; "
            "the dedup gate still decides what is eligible."
        ),
    )
    # The output name follows the selected episode, so it no longer hardcodes the
    # one episode this runner used to be pinned to.
    parser.add_argument(
        "--out", type=Path,
        default=ROOT / "runtime" / "ch2-autopilot" / "inbox" / "ch2-daily.mp4",
    )
    parser.add_argument("--engine", default="rig2d")
    parser.add_argument("--neural-engine", default="flap2d", choices=["flap2d", "auto", "musetalk", "liveportrait"])
    parser.add_argument("--full-auto", action="store_true", help="Run D14 preflight -> neural/viseme -> rig/assembler -> strict QC in one trigger; never publishes")
    parser.add_argument("--fps", type=int, default=24)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--allow-non-neural-lipsync", action="store_true")
    parser.add_argument("--allow-same-base-reuse", action="store_true")
    parser.add_argument(
        "--no-require-luxury", action="store_true",
        help="diagnostics only: skip the measured long-form luxury tier",
    )
    args = parser.parse_args(argv)

    # `--episode auto` resolves through the bank instead of a pinned literal.
    # A literal is only safe while that episode is unbuilt; once it is built the
    # dedup gate refuses it forever and the lane goes green and empty.
    # A requested episode is advisory, not a command. The workflow still passes
    # an explicit slug, and while that slug is the episode it already built the
    # dedup gate refuses it on every run -- so honouring the request literally is
    # what kept this lane green and empty for five days. If the request is not
    # eligible, fall through to selection and say so, instead of asking the same
    # question again tomorrow.
    requested = args.episode
    if args.episode != "auto":
        requested_dir = ROOT / "toonbaazi" / "production" / "episodes" / args.episode
        if requested_dir.is_dir():
            try:
                requested_verdict = render_dedup.check_render_eligibility(
                    channel="ch2", episode_dir=requested_dir,
                    state_path=render_dedup.DEFAULT_STATE_PATH, record_blocked=False,
                )
            except Exception:  # noqa: BLE001 - fall through to selection
                requested_verdict = None
            if _dedup_report_is_fresh(requested_verdict):
                requested = None  # eligible: honour the request as-is
        if requested is not None:
            print(
                f"episode_selection: requested {requested} is not eligible; "
                "selecting the next eligible episode instead"
            )
            args.episode = "auto"

    if args.episode == "auto":
        picked = select_next_episode()
        if not picked.get("ok"):
            res = {
                "schema": "CH2_QUALITY_GATE_RUNNER_V1",
                "ok": False,
                "stage": "episode_selection",
                "reason": picked.get("reason"),
                "considered": picked.get("considered") or [],
                "publishing_enabled": False,
                "authorizes_publish": False,
            }
            print(json.dumps(res, indent=2))
            return 1
        args.episode = picked["episode"]
        if args.out.name.startswith("tb-"):
            # Keep the output filename honest about which episode it holds.
            args.out = args.out.with_name(f"{args.episode}.mp4")
        print(
            "episode_selection: chose %s from %d considered"
            % (args.episode, len(picked.get("considered") or []))
        )

    if args.full_auto:
        if args.allow_non_neural_lipsync or args.allow_same_base_reuse:
            res = {
                "schema": "CH2_D14_FULL_AUTO_PIPELINE_V1",
                "ok": False,
                "stage": "override_refused",
                "reason": "full_auto_never_allows_lipsync_or_dedup_gate_bypass",
                "publishing_enabled": False,
                "authorizes_publish": False,
            }
        else:
            res = run_d14_full_auto_pipeline(
                episode=args.episode,
                out_mp4=args.out,
                render_engine=args.engine,
                neural_engine=args.neural_engine,
                fps=args.fps,
                max_retries=args.max_retries,
            )
    else:
        res = run_fresh_episode_with_quality_gate(
            episode=args.episode,
            out_mp4=args.out,
            engine=args.engine,
            fps=args.fps,
            max_retries=args.max_retries,
            require_neural_lipsync=not args.allow_non_neural_lipsync,
            allow_same_base_reuse=args.allow_same_base_reuse,
            require_luxury=not args.no_require_luxury,
        )
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
