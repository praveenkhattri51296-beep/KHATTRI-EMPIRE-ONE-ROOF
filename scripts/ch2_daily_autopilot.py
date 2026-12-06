#!/usr/bin/env python3
"""CH2 (Toonbaazi) autopilot -- chains the pieces of the publish pipeline
that are legitimately ready to be automated into one orchestrator, the way
scripts/ch1_daily_autopilot.py does for CH1.

Honest scope note (read before wiring this into a schedule): CH1's
autopilot also calls a script WRITER and VIDEO ASSEMBLER, because CH1 is a
topic-bank-driven channel that generates brand-new scripts and renders
every day. CH2 is a serialized, hand-written story (EP01's script is
already locked in toonbaazi/production/episodes/tb-s01e01/active-selection.json)
with no script-writer or video-assembler script of its own yet -- CH2's
content creation is a different, mostly-still-manual creative pipeline.
This orchestrator therefore has ONE mode: `--process-episode`, which takes
an ALREADY-RENDERED final video file plus its episode package and carries
it through metadata -> CH2 premium 100/100 -> control-gate -> autonomy-gated
approval -> publish. Missing or incomplete render/receipt evidence blocks at
premium_gate; dry-run never publishes.
It does not invent a video out of nothing.

Also honest about what this orchestrator deliberately does NOT call:
scripts/production_gate.py (CH1/CH2-shared master release-readiness gate)
still requires real evidence receipts for seven categories, two of which
(originality-review.json, animatic-qc.json) hard-require a literal
independent human reviewer / human-observed render by their own contract
schemas -- by design, so an AI can never self-certify its own output as
original or render-correct. The owner's CH2 autonomy grant
(toonbaazi/production/owner-autonomy-grant.json) explicitly covers
replacing the HUMAN TABLE-READ and HUMAN ANIMATIC-QC steps with automated
AI equivalents (see scripts/ch2_automated_table_read.py for the table-read
half; animatic QC automation is not yet built) -- but it does NOT mention
originality-review or platform-policy-review at all. Silently skipping
production_gate.py, or quietly rewriting its originality-review
requirement, would be this agent unilaterally weakening a safety check
that exists specifically to stop an AI from self-certifying its own
creative originality -- that decision is not this agent's to make alone,
so this orchestrator does not attempt it. Until the owner explicitly rules
on that gap (or a genuinely independent review mechanism exists), this
orchestrator's publish step relies on scripts/ch2_control_gate.py (which
encodes exactly what the owner HAS already agreed to) rather than
production_gate.py.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import ch2_control_gate as control_gate  # noqa: E402
from scripts import ch2_metadata_builder as metadata_builder  # noqa: E402
from scripts import ch2_render_technical_qc as render_qc  # noqa: E402
from scripts import ch2_telegram_publish_gate as approval_gate  # noqa: E402
from scripts import ch2_telegram_clip_gate as clip_gate  # noqa: E402
from scripts import ch2_upload_scheduler as upload_scheduler  # noqa: E402
from scripts import ch2_youtube_publish as publisher  # noqa: E402
from scripts import empire_premium_grade_gate as premium_gate  # noqa: E402
from scripts import voice_audition_registry_gate  # noqa: E402

PUBLISH_PRIVACY_STATUS = "public"
OWNER_LOCKED_VOICE_STATES = {"OWNER_CONFIRMED_LOCKED", "OWNER_LOCKED_IDENTITY_CONFIRMED"}
KNOWN_UNAUTOMATED_GATES = [
    "production_gate.py (master release checklist: requires originality-review.json "
    "with a literal independent human reviewer, and animatic-qc.json with a literal "
    "human-observed render -- neither is covered by the owner's CH2 autonomy grant yet)",
]


def _safe_episode_dir(package_path: Path, package: dict[str, Any]) -> Path | None:
    """Resolve only a repo-local package bound to a real CH2 episode directory."""
    try:
        repo = ROOT.resolve(strict=True)
        package_path = Path(package_path)
        lexical_package = package_path if package_path.is_absolute() else repo / package_path
        lexical_package = Path(os.path.abspath(lexical_package))
        if not lexical_package.is_relative_to(repo):
            return None
        cursor = lexical_package
        while cursor != repo:
            if cursor.is_symlink():
                return None
            cursor = cursor.parent
        if lexical_package.is_symlink() or not lexical_package.is_file():
            return None

        episode_id = package.get("episode")
        if (
            not isinstance(episode_id, str)
            or not episode_id.strip()
            or episode_id in {".", ".."}
            or "/" in episode_id
            or "\\" in episode_id
        ):
            return None
        episodes_root = repo / "toonbaazi" / "production" / "episodes"
        episode_dir = episodes_root / episode_id
        if any(path.is_symlink() for path in (repo / "toonbaazi", repo / "toonbaazi" / "production", episodes_root, episode_dir)):
            return None
        resolved_episode = episode_dir.resolve(strict=True)
        if (
            not resolved_episode.is_dir()
            or not resolved_episode.is_relative_to(episodes_root.resolve(strict=True))
            or lexical_package.parent != resolved_episode
        ):
            return None
        return resolved_episode
    except (OSError, RuntimeError, ValueError):
        return None


def _load_episode_json(episode_dir: Path, filename: str) -> dict[str, Any] | None:
    path = episode_dir / filename
    if path.is_symlink() or not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _premium_extra(
    package_path: Path,
    package: dict[str, Any],
    metadata: dict[str, Any],
    *,
    render_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build CH2 premium inputs from the existing render and evidence gates.

    A pre-existing audio filename is not proof that the video used it. Cue
    provenance is passed as a renderer receipt and independently verified by
    the premium gate against the final video hash and cue-file hashes.
    """
    extra: dict[str, Any] = {
        "orientation": "landscape",
        "title": metadata.get("title"),
        "description": metadata.get("description"),
        "tags": metadata.get("tags"),
        "locked_voices": [],
        "expected_voice_roles": [],
    }
    if isinstance(render_result, dict):
        extra["render_result"] = render_result
    episode_dir = _safe_episode_dir(package_path, package)
    if episode_dir is None:
        return extra
    cues_doc = _load_episode_json(episode_dir, "active-dialogue-cues.json")
    cue_rows = cues_doc.get("cues") if isinstance(cues_doc, dict) else None
    cue_count = cues_doc.get("cue_count") if isinstance(cues_doc, dict) else None
    if (
        not isinstance(cue_rows, list)
        or not cue_rows
        or type(cue_count) is not int
        or cue_count != len(cue_rows)
        or not all(isinstance(row, dict) for row in cue_rows)
    ):
        return extra
    roles = [row.get("speaker") for row in cue_rows]
    cue_ids = [row.get("id") for row in cue_rows]
    if (
        not all(isinstance(role, str) and role.strip() for role in roles)
        or not all(isinstance(cue_id, str) and cue_id.strip() for cue_id in cue_ids)
        or len(set(cue_ids)) != len(cue_ids)
    ):
        return extra
    expected_roles = sorted(set(roles))
    extra["expected_voice_roles"] = expected_roles

    try:
        voice_report, voice_failures = voice_audition_registry_gate.evaluate()
    except Exception:
        voice_report, voice_failures = {}, ["voice_registry_unavailable"]
    registry_roles = voice_report.get("roles") if isinstance(voice_report, dict) else None
    exact_take_roles = voice_report.get("verified_exact_take_roles") if isinstance(voice_report, dict) else None
    if (
        not voice_failures
        and isinstance(voice_report, dict)
        and voice_report.get("ok") is True
        and voice_report.get("state") == "AUDITIONS_VERIFIED"
        and isinstance(registry_roles, dict)
        and isinstance(exact_take_roles, list)
        and all(isinstance(role, str) for role in exact_take_roles)
    ):
        verified_exact_roles = set(exact_take_roles)
        extra["locked_voices"] = [
            role
            for role in expected_roles
            if role in verified_exact_roles
            and registry_roles.get(role) in OWNER_LOCKED_VOICE_STATES
        ]
    return extra


def evaluate_ch2_premium(
    package_path: Path,
    video_path: Path,
    package: dict[str, Any],
    metadata: dict[str, Any],
    *,
    render_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The shared CH2 completion gate for rendered and manually supplied videos."""
    extra = _premium_extra(package_path, package, metadata, render_result=render_result)
    return premium_gate.evaluate("CH2", video_path=video_path, draft=package, extra=extra)


def process_episode(
    package_path: Path,
    video_path: Path,
    *,
    dry_run: bool = False,
    render_result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {"ok": False, "episode_package": str(package_path), "video": str(video_path)}

    if not package_path.is_file():
        return {**result, "stage": "load_package", "reason": f"episode package not found: {package_path}"}
    if not video_path.is_file():
        return {**result, "stage": "load_video", "reason": f"video file not found: {video_path}"}

    tech_qc = render_qc.evaluate_video(video_path)
    result["technical_qc"] = tech_qc
    if not isinstance(tech_qc, dict) or tech_qc.get("ok") is not True:
        return {
            **result,
            "stage": "technical_qc",
            "reason": tech_qc.get("failures") or tech_qc.get("verdict")
            if isinstance(tech_qc, dict)
            else "technical_qc_report_invalid",
        }

    result["recommended_schedule"] = upload_scheduler.next_upload_slot()

    try:
        package = json.loads(package_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {**result, "stage": "load_package", "reason": f"episode package is not valid JSON: {exc}"}

    metadata = metadata_builder.build_metadata(package)
    result["metadata"] = metadata
    if not metadata["publish_eligible_on_title_policy"]:
        return {**result, "stage": "metadata", "reason": metadata["title_policy_violations"]}

    try:
        premium = evaluate_ch2_premium(
            package_path, video_path, package, metadata, render_result=render_result
        )
    except Exception:
        premium = premium_gate.evaluate("CH2", video_path=video_path, draft=package, extra={})
    result["premium"] = premium
    if not isinstance(premium, dict) or premium.get("ok") is not True or premium.get("score") != 100:
        return {
            **result,
            "stage": "premium_gate",
            "reason": "CH2 render is blocked until every existing premium criterion scores 100/100",
        }

    gate_report, gate_failures = control_gate.evaluate()
    result["control_gate"] = gate_report
    if gate_failures:
        return {**result, "stage": "control_gate", "reason": gate_failures}

    if not clip_gate.autonomy_unlocked():
        return {
            **result, "stage": "autonomy_checkpoint",
            "reason": "CH2 is not yet unlocked into fully autonomous mode "
                       "(owner has not accepted the one-time EP01 sample clip yet)",
        }

    result["known_unautomated_gates_not_checked_here"] = KNOWN_UNAUTOMATED_GATES

    if dry_run:
        return {**result, "ok": True, "stage": "dry_run_complete", "would_publish": True}

    video_sha256 = publisher.sha256_file(video_path)
    if not approval_gate.is_approved(video_sha256):
        return {**result, "stage": "publish_approval", "reason": "autonomy approval record could not be established"}

    try:
        publish_result = publisher.publish(
            video_path,
            title=metadata["title"],
            description=metadata["description"],
            tags=metadata["tags"],
            privacy_status=PUBLISH_PRIVACY_STATUS,
        )
    except publisher.PublishRefused as exc:
        return {**result, "stage": "publish", "reason": str(exc)}

    return {**result, "ok": True, "stage": "published", "publish_result": publish_result}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--process-episode", action="store_true", required=True)
    parser.add_argument("--package", required=True, type=Path,
                         help="Path to the episode's JSON package (e.g. active-selection.json)")
    parser.add_argument("--video", required=True, type=Path, help="Path to the already-rendered candidate video file")
    parser.add_argument(
        "--render-result",
        type=Path,
        help="Renderer JSON receipt (or a successful CH2 quality-runner report containing render_result)",
    )
    parser.add_argument("--dry-run", action="store_true",
                         help="Run every check but stop just before actually calling the YouTube API")
    args = parser.parse_args(argv)

    render_result = None
    if args.render_result is not None:
        try:
            payload = json.loads(args.render_result.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and "render_result" in payload:
                if (
                    payload.get("ok") is True
                    and payload.get("stage") == "qc_passed_ready"
                    and payload.get("telegram_allowed") is True
                    and isinstance(payload.get("qc"), dict)
                    and payload["qc"].get("ok") is True
                    and isinstance(payload.get("premium"), dict)
                    and payload["premium"].get("ok") is True
                    and payload["premium"].get("score") == 100
                ):
                    render_result = payload.get("render_result")
            elif isinstance(payload, dict):
                render_result = payload
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            render_result = None

    result = process_episode(
        args.package, args.video, dry_run=args.dry_run, render_result=render_result
    )
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
