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
it through metadata -> control-gate -> autonomy-gated approval -> publish.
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

PUBLISH_PRIVACY_STATUS = "public"
KNOWN_UNAUTOMATED_GATES = [
    "production_gate.py (master release checklist: requires originality-review.json "
    "with a literal independent human reviewer, and animatic-qc.json with a literal "
    "human-observed render -- neither is covered by the owner's CH2 autonomy grant yet)",
]


def process_episode(package_path: Path, video_path: Path, *, dry_run: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {"ok": False, "episode_package": str(package_path), "video": str(video_path)}

    if not package_path.is_file():
        return {**result, "stage": "load_package", "reason": f"episode package not found: {package_path}"}
    if not video_path.is_file():
        return {**result, "stage": "load_video", "reason": f"video file not found: {video_path}"}

    tech_qc = render_qc.evaluate_video(video_path)
    result["technical_qc"] = tech_qc
    if not tech_qc.get("ok"):
        return {**result, "stage": "technical_qc", "reason": tech_qc.get("failures") or tech_qc.get("verdict")}

    result["recommended_schedule"] = upload_scheduler.next_upload_slot()

    try:
        package = json.loads(package_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {**result, "stage": "load_package", "reason": f"episode package is not valid JSON: {exc}"}

    metadata = metadata_builder.build_metadata(package)
    if not metadata["publish_eligible_on_title_policy"]:
        return {**result, "stage": "metadata", "reason": metadata["title_policy_violations"], "metadata": metadata}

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

    result["metadata"] = metadata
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
    parser.add_argument("--video", required=True, type=Path, help="Path to the already-rendered final video file")
    parser.add_argument("--dry-run", action="store_true",
                         help="Run every check but stop just before actually calling the YouTube API")
    args = parser.parse_args(argv)

    result = process_episode(args.package, args.video, dry_run=args.dry_run)
    print(json.dumps(result, indent=2, default=str))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
