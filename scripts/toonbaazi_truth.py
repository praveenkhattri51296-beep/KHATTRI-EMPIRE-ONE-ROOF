#!/usr/bin/env python3
"""Fast, read-only verifier for Toonbaazi's single repository truth index."""
from __future__ import annotations

import argparse
import hashlib
import json
import shlex
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRUTH = ROOT / "toonbaazi/truth.json"
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from scripts.v1_release_evidence import _read, _object


def load(path: Path) -> dict:
    raw, _ = _read(path.absolute(), 2_000_000)
    return _object(raw)


def sha256(path: Path) -> str:
    raw, _ = _read(path.absolute(), 2_000_000)
    return hashlib.sha256(raw).hexdigest()


def verify() -> dict:
    started = time.perf_counter()
    failures: list[str] = []
    truth = load(TRUTH)

    if not (ROOT / ".git").exists():
        failures.append("repository root is not the source of truth")
    source = truth.get("source_of_truth", {})
    if source.get("repository_only") is not True or any(source.get(k) is not False for k in (
        "cloud_files_are_authority", "jarvis_is_toonbaazi_authority", "legacy_hybrid_is_toonbaazi_authority"
    )):
        failures.append("authority boundary drift")

    canon_path = ROOT / truth["series"]["blueprint_path"]
    script_path = ROOT / truth["active_episode"]["script_path"]
    selection_path = ROOT / truth["active_episode"]["selection_path"]
    for label, path in (("series canon", canon_path), ("active script", script_path), ("active selection", selection_path)):
        if not path.is_file():
            failures.append(f"missing {label}: {path.relative_to(ROOT)}")
    forbidden = ROOT / truth["forbidden_duplicate_active_script"]
    if forbidden.exists():
        failures.append("duplicate active script exists")
    for rel in truth.get("inactive_comparison_only", []):
        if not (ROOT / rel).is_file():
            failures.append(f"missing comparison evidence: {rel}")

    if canon_path.is_file():
        canon = load(canon_path)
        channel = load(ROOT / "config/channel-dna.json")
        if channel.get("canonical") != truth["series"]["blueprint_path"]:
            failures.append("channel canon pointer drift")
        if canon.get("system_name") != truth["series"]["name"]:
            failures.append("series name drift")
        if truth["series"].get("creative_quality_score") is not None:
            failures.append("unearned series quality score")

    active_hash = sha256(script_path) if script_path.is_file() else None
    if selection_path.is_file():
        selection = load(selection_path)
        if selection.get("active_script") != truth["active_episode"]["script_path"]:
            failures.append("active script pointer drift")
        if selection.get("active_script_sha256") != active_hash:
            failures.append("active script hash drift")
        if selection.get("creative_identity") != "selected_version_b":
            failures.append("active creative identity drift")
        if selection.get("status") != "selected_version_b_unique_active_final_story_approval_pending":
            failures.append("active approval state drift")

    preflight = load(ROOT / "toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-preflight-v1.json")
    baseline = truth["active_episode"]["historical_scored_baseline"]
    if preflight.get("historical_scored_baseline_sha256") != baseline.get("sha256"):
        failures.append("historical scored baseline hash drift")
    if preflight.get("active_production_revision_sha256") != active_hash:
        failures.append("active production revision hash drift")
    if preflight.get("active_production_revision_score") is not None or preflight.get("score_transfer_to_active_revision") is not False:
        failures.append("historical score transferred to changed active script")
    if truth["active_episode"].get("active_revision_quality_score") is not None:
        failures.append("unearned active final quality score")
    page_score = truth["active_episode"].get("active_revision_page_score", {})
    if page_score.get("reported") != 84 or page_score.get("raw") != 93 or page_score.get("evidence_cap") != 84:
        failures.append("exact active page score drift")
    # The compact score index must describe this revision, not the historical
    # comparison candidate. This checks consistency, never awards a new score.
    page_rows = [row for row in truth.get("scores", [])
                 if isinstance(row, dict) and row.get("id") == "active_script_exact_page_review"]
    fields = {"raw_value": "raw", "evidence_cap": "evidence_cap", "value": "reported"}
    if (len(page_rows) != 1 or any(
            type(page_rows[0].get(key)) is not int
            or page_rows[0][key] != page_score.get(source_key)
            for key, source_key in fields.items())):
        failures.append("active page score summary drift")

    comparison = load(ROOT / "toonbaazi/production/episodes/tb-s01e01/ultimate-battle/comparison.json")
    totals = {key: sum(row[key] for row in comparison["dimensions"].values()) for key in (
        "owner_original", "repository_v1", "version_a", "version_b"
    )}
    expected = {"owner_original": 71, "repository_v1": 77, "version_a": 88, "version_b": 89}
    if totals != expected:
        failures.append("historical page comparison drift")

    governance = load(ROOT / "toonbaazi/production/reality-board-structure-audit.json")
    accountability = load(ROOT / "toonbaazi/production/team-accountability-system.json")
    if governance.get("score") != 100:
        failures.append("governance structure score drift")
    if accountability.get("current_execution_score") is not None:
        failures.append("unearned team execution score")

    state = truth.get("state", {})
    required_false = (
        "creative_quality_proven", "final_story_approved", "artwork_proven", "audio_proven",
        "rights_proven", "human_qc_proven", "owner_publish_approval", "release_ready"
    )
    if any(state.get(key) is not False for key in required_false):
        failures.append("ready was confused with proven")
    if (type(state.get("verified_external_receipts")) is not int
            or type(state.get("required_external_receipts")) is not int
            or state.get("verified_external_receipts") != 0 or state.get("required_external_receipts") != 6):
        failures.append("external receipt state drift")
    if truth.get("freeze", {}).get("status") != "OPEN":
        failures.append("truth was frozen before proof and owner approval")

    owner_memory = truth.get("owner_operating_memory", {})
    if not owner_memory.get("path") or not (ROOT / owner_memory["path"]).is_file():
        failures.append("missing owner operating memory")
    if owner_memory.get("dangerous_actions") != "PERMANENTLY_LOCKED_PENDING_EXPLICIT_OWNER_PERMISSION":
        failures.append("dangerous-action lock drift")
    if owner_memory.get("repeat_emoji") != "🔁" or owner_memory.get("numbered_pending") is not True:
        failures.append("owner recap/repeat protocol drift")

    next_episode = truth.get("next_episode_system", {})
    for key in ("pipeline_path", "reference_registry_path", "channel_lock_path", "ep01_stage_score_path", "active_dashboard_review", "active_table_read_packet", "active_table_read_dashboard", "active_animatic_retention_packet", "active_animatic_retention_dashboard", "season_evolution_contract", "season1_upgrade_contract", "season2_treatment_lab", "series_blueprint_score", "ep01_global_craft_dialogue_audit", "ep01_generated_concept_receipt", "ep01_pre_voice_readiness", "ep01_voice_casting_lock", "voice_engine_research", "voice_production_system", "voice_lab_dashboard", "team_work_dashboard", "score_proof_dashboard", "ep01_rough_timing_player", "ep01_step_by_step_master_status", "master_workboard", "master_workboard_dashboard"):
        rel = next_episode.get(key)
        if not rel or not (ROOT / rel).is_file():
            failures.append(f"missing next-episode authority: {key}")
    if next_episode.get("automatic_routing") is not True or next_episode.get("automatic_fail_closed_gates") is not True:
        failures.append("next-episode automation contract drift")
    if next_episode.get("automatic_owner_approval") is not False or next_episode.get("automatic_publish_authority") is not False:
        failures.append("automation exceeded owner authority")
    if next_episode.get("youtube_analytics_connected") is not False:
        failures.append("unverified YouTube analytics connection")

    for score in truth.get("scores", []):
        command = score.get("command", "")
        parts = shlex.split(command)
        if len(parts) < 2 or parts[0] not in ("python", "python3") or not (ROOT / parts[1]).is_file():
            failures.append(f"score command missing: {score.get('id')}")

    elapsed = time.perf_counter() - started
    target = float(truth.get("freeze", {}).get("target_seconds", 1.0))
    if elapsed >= target:
        failures.append(f"verification exceeded {target:.3f}s target")
    return {
        "ok": not failures,
        "failures": failures,
        "source_of_truth": "repository",
        "series_blueprint": "Series Canon",
        "active_script": "Selected Version B",
        "active_script_sha256": active_hash,
        "historical_version_b_score": 89,
        "active_revision_score": None,
        "active_revision_page_score": page_score.get("reported"),
        "planning_ready": state.get("planning_ready"),
        "proven": False,
        "release_ready": False,
        "freeze": truth.get("freeze", {}).get("status"),
        "elapsed_seconds": round(elapsed, 6),
        "target_seconds": target,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true", help="Verify all authority, score, proof and freeze boundaries")
    args = parser.parse_args()
    try:
        result = verify()
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        result = {"ok": False, "proven": False, "release_ready": False,
                  "failures": ["truth input unavailable, malformed or unsafe"]}
    if args.verify:
        print(json.dumps(result, indent=2))
    else:
        print("PASS" if result["ok"] else "FAIL", "— repo truth")
        print("Series Canon | Active: Selected Version B | Ready ≠ proven | Freeze: OPEN")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
