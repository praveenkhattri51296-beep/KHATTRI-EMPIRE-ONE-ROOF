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

from scripts import ch2_daily_autopilot as daily_autopilot  # noqa: E402
from scripts import ch2_render_technical_qc as tech_qc  # noqa: E402
from scripts import ch2_video_assembler as assembler  # noqa: E402
from scripts import telegram_render_dedup as render_dedup  # noqa: E402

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


def run_fresh_episode_with_quality_gate(
    *,
    episode: str = "tb-s01e01",
    out_mp4: Path,
    engine: str = "rig2d",
    fps: int = 24,
    max_retries: int = 2,
    require_neural_lipsync: bool = True,
    allow_same_base_reuse: bool = False,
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
                rehearsal_tts=True,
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


def _persist_state(state_path: Path, report: dict[str, Any]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(state_path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episode", default="tb-s01e01")
    parser.add_argument("--out", type=Path, default=ROOT / "runtime" / "ch2-autopilot" / "inbox" / "tb-s01e01.mp4")
    parser.add_argument("--engine", default="rig2d")
    parser.add_argument("--fps", type=int, default=24)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--allow-non-neural-lipsync", action="store_true")
    parser.add_argument("--allow-same-base-reuse", action="store_true")
    args = parser.parse_args(argv)
    res = run_fresh_episode_with_quality_gate(
        episode=args.episode,
        out_mp4=args.out,
        engine=args.engine,
        fps=args.fps,
        max_retries=args.max_retries,
        require_neural_lipsync=not args.allow_non_neural_lipsync,
        allow_same_base_reuse=args.allow_same_base_reuse,
    )
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
