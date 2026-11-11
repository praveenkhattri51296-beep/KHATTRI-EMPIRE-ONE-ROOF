"""Deterministic Toonbaazi Hybrid V2 production gates."""
from __future__ import annotations
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

REQUIRED_BEATS = {
    "cold_open_contradiction", "character_desire", "inciting_mistake",
    "escalation_1", "escalation_2", "midpoint_reversal", "relationship_cost",
    "false_resolution", "earned_payoff", "callback_or_season_thread",
}
CORE = {"Khattri", "Rocky", "Golu"}


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_drive_manifest(manifest: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    roles = {s.get("role") for s in manifest.get("sources", [])}
    for role in ("hybrid_dna_v1", "long_form_master", "latest_handoff", "god_tier_json"):
        if role not in roles: errors.append(f"drive source missing: {role}")
    for source in manifest.get("sources", []):
        if not source.get("locked"): errors.append(f"drive source not locked: {source.get('role')}")
        if len(source.get("sha256", "")) != 64: errors.append(f"bad source sha256: {source.get('role')}")
        if not source.get("drive_id"): errors.append(f"drive id missing: {source.get('role')}")
    return errors


def validate_hybrid(dna: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    fmt = dna.get("format", {})
    runtime = fmt.get("runtime_seconds", {})
    if runtime.get("minimum") != 300 or runtime.get("maximum") != 600:
        errors.append("runtime lock must be exactly 300..600 seconds")
    if fmt.get("fps") != 30: errors.append("fps must be 30")
    if fmt.get("audio_hz") != 44100: errors.append("audio must be 44.1 kHz")
    if fmt.get("shorts") != "derived_only_after_finished_episode":
        errors.append("shorts must be derived only")
    if set(dna.get("story_engine", {}).get("required_beats", [])) != REQUIRED_BEATS:
        errors.append("story beat lock incomplete")
    voices = dna.get("voice_dna", {})
    for name, hz in (("Khattri", 112.1), ("Rocky", 109.1), ("Golu", 121.0)):
        if abs(float(voices.get(name, {}).get("pitch_hz", 0)) - hz) > 0.05:
            errors.append(f"voice DNA drift: {name}")
    if dna.get("ensemble_lock", {}).get("Khattri") is None:
        errors.append("Khattri balance lock missing")
    return errors


def validate_episode(job: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    slug = job.get("slug", "?")
    runtime = job.get("runtime_target_sec")
    if type(runtime) is not int or not 300 <= runtime <= 600:
        errors.append(f"{slug}: runtime outside 300..600")
    if job.get("kind") != "long": errors.append(f"{slug}: main bank item must be long")
    if job.get("fps") != 30: errors.append(f"{slug}: fps must be 30")
    if job.get("audio_hz") != 44100: errors.append(f"{slug}: audio must be 44100 Hz")
    if not CORE.issubset(set(job.get("cast", []))) and job.get("episode", 99) < 12:
        errors.append(f"{slug}: core trio missing")
    missing = REQUIRED_BEATS - set(job.get("story_beats", []))
    if missing: errors.append(f"{slug}: missing beats {','.join(sorted(missing))}")
    acts = job.get("acts", [])
    ratios = [a.get("end_ratio") for a in acts]
    if len(acts) < 3 or ratios != sorted(ratios) or ratios[-1:] != [1.0]:
        errors.append(f"{slug}: invalid act progression")
    packaging = job.get("packaging", {})
    for field in ("title_hypothesis", "curiosity_gap", "thumbnail_lead", "thumbnail_conflict"):
        if not packaging.get(field): errors.append(f"{slug}: packaging {field} missing")
    if not isinstance(packaging.get("focal_elements"), int) or not 1 <= packaging["focal_elements"] <= 3:
        errors.append(f"{slug}: thumbnail must have 1-3 focal elements")
    if job.get("approval") not in ("not_approved", "approved"):
        errors.append(f"{slug}: explicit approval state required")
    return errors


def validate_season(jobs: list[dict[str, Any]], window: int = 3) -> list[str]:
    errors: list[str] = []
    episodes = [j.get("episode") for j in jobs]
    if len(episodes) != len(set(episodes)): errors.append("duplicate episode number")
    if episodes != sorted(episodes): errors.append("episodes not sorted")
    for job in jobs: errors.extend(validate_episode(job))
    for start in range(max(0, len(jobs) - window + 1)):
        group = jobs[start:start + window]
        owners = Counter(j.get("payoff_owner") for j in group)
        leads = Counter(j.get("packaging", {}).get("thumbnail_lead") for j in group)
        if owners and owners.most_common(1)[0][1] > 2:
            errors.append(f"episodes {group[0]['episode']}-{group[-1]['episode']}: payoff owner repeats >2")
        if leads and leads.most_common(1)[0][1] > 2:
            errors.append(f"episodes {group[0]['episode']}-{group[-1]['episode']}: lead repeats >2")
    return errors


def validate_characters(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    required = {"silhouette", "motive", "flaw", "dialogue_rhythm", "comedic_engine", "relationships", "season_arc"}
    chars = data.get("characters", {})
    for name in ("Khattri", "Rocky", "Golu", "Rahul", "Simran", "Bunty", "Staff"):
        missing = required - set(chars.get(name, {}))
        if missing: errors.append(f"{name}: character fields missing {','.join(sorted(missing))}")
    silhouettes = [chars.get(n, {}).get("silhouette") for n in ("Khattri", "Rocky", "Golu")]
    if len(set(silhouettes)) != 3: errors.append("core silhouettes must be distinct")
    return errors


def validate_continuity(data: dict[str, Any], episodes: set[int]) -> list[str]:
    errors: list[str] = []
    ids: set[str] = set()
    for thread in data.get("threads", []):
        tid = thread.get("id")
        if not tid or tid in ids: errors.append(f"duplicate or missing continuity id: {tid}")
        ids.add(tid)
        if thread.get("opened_episode") not in episodes: errors.append(f"{tid}: opened episode not registered")
        payoff = thread.get("expected_payoff_episode")
        if payoff is not None and payoff not in episodes: errors.append(f"{tid}: payoff episode not registered")
        if thread.get("status") not in ("open", "carried", "paid", "retired", "planned"):
            errors.append(f"{tid}: invalid continuity status")
    return errors


def validate_pipeline(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    stages = set(data.get("stages", []))
    for stage in ("character_animation", "lip_sync", "technical_qc", "human_story_qc", "owner_approval"):
        if stage not in stages: errors.append(f"pipeline stage missing: {stage}")
    delivery = data.get("required_delivery", {})
    if delivery.get("fps") != 30 or delivery.get("audio_hz") != 44100:
        errors.append("pipeline delivery DNA drift")
    if not data.get("lip_sync", {}).get("required"):
        errors.append("lip sync must be required")
    return errors

def audit(root: Path) -> dict[str, Any]:
    dna = load(root / "toonbaazi/hybrid-v2.json")
    bank = load(root / "toonbaazi/episodes.json")
    manifest = load(root / "toonbaazi/dna/drive-source-manifest.json")
    characters = load(root / "toonbaazi/characters.json")
    continuity = load(root / "toonbaazi/production/continuity-ledger.json")
    pipeline = load(root / "toonbaazi/production/pipeline.json")
    jobs = bank.get("jobs", [])
    groups = {
        "drive_sources": validate_drive_manifest(manifest),
        "hybrid_v2": validate_hybrid(dna),
        "characters": validate_characters(characters),
        "season": validate_season(jobs),
        "continuity": validate_continuity(continuity, {j.get("episode") for j in jobs}),
        "pipeline": validate_pipeline(pipeline),
    }
    errors = [error for values in groups.values() for error in values]
    return {
        "ok": not errors, "errors": errors, "groups": groups,
        "episodes": len(bank.get("jobs", [])),
        "drive_sources": len(manifest.get("sources", [])),
        "canon_digest": hashlib.sha256(
            json.dumps({"dna": dna, "bank": bank, "manifest": manifest, "characters": characters, "continuity": continuity, "pipeline": pipeline}, sort_keys=True).encode()
        ).hexdigest(),
    }
