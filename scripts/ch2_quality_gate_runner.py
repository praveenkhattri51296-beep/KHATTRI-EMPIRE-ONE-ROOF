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
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_render_technical_qc as tech_qc  # noqa: E402
from scripts import ch2_video_assembler as assembler  # noqa: E402
from scripts import telegram_render_dedup as render_dedup  # noqa: E402

DEFAULT_STATE_PATH = ROOT / "state" / "ch2-autopilot-state.json"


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
        if not pre_dedup.get("ok"):
            report = {
                "schema": "CH2_QUALITY_GATE_RUNNER_V1",
                "ok": False,
                "blocked_before_render": True,
                "telegram_allowed": False,
                "stage": "render_dedup",
                "reason": pre_dedup.get("reason"),
                "visual_style_locked": style_locked,
                "dedup": pre_dedup,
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
            last_render = assembler.render_mp4(
                ep_dir,
                out_mp4,
                sample_clip=False,
                expanded=True,
                rehearsal_tts=True,
                engine=cur_engine,
                width=1920,
                height=1080,
                fps=cur_fps,
            )
            if not last_render.get("ok"):
                heal_actions.append(f"render_failed_attempt_{attempt}:{last_render.get('reason')}")
                continue

        last_qc = tech_qc.evaluate_strict_quality_gate(
            out_mp4,
            episode_dir=ep_dir,
            render_result=last_render,
            min_duration_sec=300.0,
            max_duration_sec=600.0,
            require_neural_lipsync=require_neural_lipsync,
        )
        if last_qc.get("ok"):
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
            if not post_dedup.get("ok"):
                report = {
                    "schema": "CH2_QUALITY_GATE_RUNNER_V1",
                    "ok": False,
                    "telegram_allowed": False,
                    "stage": "post_render_dedup",
                    "reason": post_dedup.get("reason"),
                    "heal_actions": heal_actions,
                    "qc": last_qc,
                    "dedup": post_dedup,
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
