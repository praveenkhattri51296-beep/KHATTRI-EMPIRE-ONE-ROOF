"""Deterministic TOONBAAZI ULTIMATE EXTREME GOD TIER production gates."""
from __future__ import annotations
import hashlib
import json
import os
import stat
from collections import Counter
from pathlib import Path
from typing import Any
from .creative_engine import _load as load, validate_battle

REQUIRED_BEATS = {
    "cold_open_contradiction", "character_desire", "inciting_mistake",
    "escalation_1", "escalation_2", "midpoint_reversal", "relationship_cost",
    "false_resolution", "earned_payoff", "callback_or_season_thread",
}
CORE = {"Khattri", "Rocky", "Golu"}



MAX_TREE_FILES = 256
MAX_TREE_DIRS = 256
# Owner-selected CH2 EP01 evidence (keyframes + title cards, Dec 2026) pushed
# the tracked canon tree past the old 12MB bound; the cap bounds digest work,
# not trust, so it tracks the real evidence set.
MAX_TREE_BYTES = 220_000_000


def tree_digest(path: Path) -> str:
    from scripts.v1_release_evidence import MAX_FILE, _plain_dirs, _read, _stamp, _recheck_file_stamps
    path = path.absolute()
    _plain_dirs(path)
    # Root consumes one directory unit even when it is empty. Refuse before
    # scanning if it cannot fit; children consume a unit before enqueueing.
    if MAX_TREE_DIRS < 1:
        raise ValueError('episode directory limit exceeded')
    pending = [path]
    directories = []
    files = []
    while pending:
        directory = pending.pop()
        directories.append((directory, _stamp(directory.lstat(), stat.S_ISDIR)))
        with os.scandir(directory) as entries:
            for entry in entries:
                item = Path(entry.path)
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    _stamp(info, stat.S_ISDIR)
                    if len(directories) + len(pending) >= MAX_TREE_DIRS:
                        raise ValueError('episode directory limit exceeded')
                    pending.append(item)
                else:
                    _stamp(info, stat.S_ISREG)
                    if len(files) >= MAX_TREE_FILES:
                        raise ValueError('episode file limit exceeded')
                    files.append(item)
    digest = hashlib.sha256()
    total = 0
    reads = []
    for item in sorted(files):
        raw, stamp = _read(item, min(MAX_FILE, MAX_TREE_BYTES - total))
        reads.append((item, stamp))
        total += len(raw)
        digest.update(str(item.relative_to(path)).encode())
        digest.update(b"\0")
        digest.update(raw)
        digest.update(b"\0")
    # A stable individual read does not make the whole tree stable. In-place
    # writes/link changes to an earlier file need not alter its directory stamp.
    _recheck_file_stamps(reads)
    for directory, before in directories:
        if _stamp(directory.lstat(), stat.S_ISDIR) != before:
            raise ValueError('episode directory changed during hashing')
    return digest.hexdigest()


def validate_drive_manifest(manifest: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return ['invalid drive manifest']
    sources = manifest.get('sources')
    if not isinstance(sources, list) or len(sources) > 256:
        return ['invalid drive source list']
    roles = set()
    for source in sources:
        if not isinstance(source, dict):
            errors.append('invalid drive source row')
            continue
        role = source.get('role')
        if not isinstance(role, str) or not role.strip() or len(role) > 128:
            errors.append('invalid drive source role')
        elif role in roles:
            errors.append('duplicate drive source role')
        else:
            roles.add(role)
        if source.get('locked') is not True:
            errors.append('drive source not locked')
        sha = source.get('sha256')
        if not isinstance(sha, str) or len(sha) != 64 or any(c not in '0123456789abcdefABCDEF' for c in sha):
            errors.append('bad source sha256')
        identity = source.get('drive_id')
        if not isinstance(identity, str) or not identity.strip():
            errors.append('drive id missing or invalid')
    for role in ("hybrid_dna_v1", "long_form_master", "latest_handoff", "god_tier_json"):
        if role not in roles: errors.append(f"drive source missing: {role}")
    return errors


def validate_named_canon(dna: dict[str, Any]) -> list[str]:
    # Reject malformed containers before membership/set/get operations. Never
    # repair source canon or let malformed input abort the remaining audit.
    if not isinstance(dna, dict):
        return ['invalid named canon object']
    for name in ('canon_basis', 'originality_lock', 'format', 'story_engine',
                 'voice_dna', 'ensemble_lock'):
        if not isinstance(dna.get(name), dict):
            return ['invalid named canon section: ' + name]
    sequences = (dna.get('inherits'), dna['originality_lock'].get('author_from_zero'),
                 dna['originality_lock'].get('forbidden'),
                 dna['story_engine'].get('required_beats'))
    if any(not isinstance(values, list) or any(not isinstance(value, str) for value in values)
           for values in sequences):
        return ['invalid named canon rule list']
    if (any(not isinstance(dna['canon_basis'].get(name), str)
            for name in ('legacy_hybrid_status', 'identity_rule'))
            or not isinstance(dna['format'].get('runtime_seconds'), dict)):
        return ['invalid named canon boundary or runtime object']
    errors: list[str] = []
    exact_name = "TOONBAAZI ULTIMATE EXTREME GOD TIER"
    if dna.get("system_name") != exact_name or dna.get("public_brand_name") != "Toonbaazi":
        errors.append("owner-named internal/public identity boundary drift")
    if dna.get("status") != "owner_named_working_canon":
        errors.append("owner-named canon status missing")
    inherits = set(dna.get("inherits", []))
    if "hybrid_dna_v1" in inherits or "owner_creative_lock_v2" not in inherits:
        errors.append("legacy Hybrid source is active authority or owner lock is missing")
    basis = dna.get("canon_basis", {})
    if "historical measurement input only" not in basis.get("legacy_hybrid_status", ""):
        errors.append("legacy Hybrid source boundary missing")
    if "independently authored" not in basis.get("identity_rule", ""):
        errors.append("independent identity rule missing")
    originality = dna.get("originality_lock", {})
    authored = set(originality.get("author_from_zero", []))
    required_authored = {"premise", "causality", "characters", "relationships", "dialogue", "jokes", "performance", "visual compositions", "staging", "music", "sound design", "payoff"}
    if not required_authored.issubset(authored):
        errors.append("independent authorship coverage incomplete")
    if "same-but-different imitation target" not in originality.get("forbidden", []):
        errors.append("same-but-different imitation rejection missing")
    fmt = dna.get("format", {})
    runtime = fmt.get("runtime_seconds", {})
    if runtime.get("minimum") != 300 or runtime.get("maximum") != 600:
        errors.append("runtime lock must be exactly 300..600 seconds")
    if type(fmt.get("fps")) is not int or fmt.get("fps") != 30:
        errors.append("fps must be 30")
    if type(fmt.get("audio_hz")) is not int or fmt.get("audio_hz") != 44100:
        errors.append("audio must be 44.1 kHz")
    if type(fmt.get('minimum_audio_kbps')) is not int or fmt.get('minimum_audio_kbps') != 64:
        errors.append('minimum audio bitrate lock must be 64 kbps')
    if fmt.get("shorts") != "derived_only_after_finished_episode":
        errors.append("shorts must be derived only")
    if set(dna.get("story_engine", {}).get("required_beats", [])) != REQUIRED_BEATS:
        errors.append("story beat lock incomplete")
    voices = dna.get("voice_dna", {})
    # Preserve the four existing measured observations, not a command to
    # flatten acting or a replacement for consent, listening and media QC.
    for name, hz, sd in (("Khattri", 112.1, 3.4), ("Rocky", 109.1, 10.9),
                         ("Golu", 121.0, 17.4), ("Staff", 140.1, 18.4)):
        voice = voices.get(name)
        pitch = voice.get('pitch_hz') if isinstance(voice, dict) else None
        if type(pitch) not in (int, float) or not hz - 0.05 <= pitch <= hz + 0.05:
            errors.append(f"voice DNA drift: {name}")
        variation = voice.get('pitch_sd') if isinstance(voice, dict) else None
        tolerance = voice.get('tolerance_hz') if isinstance(voice, dict) else None
        if type(variation) not in (int, float) or not sd - 0.05 <= variation <= sd + 0.05:
            errors.append(f'voice variation drift: {name}')
        if type(tolerance) not in (int, float) or tolerance != 8:
            errors.append(f'voice tolerance drift: {name}')
    if dna.get("ensemble_lock", {}).get("Khattri") is None:
        errors.append("Khattri balance lock missing")
    return errors


def validate_episode(job: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(job, dict):
        return ['invalid episode object']
    slug = job.get("slug", "?")
    if not isinstance(job.get('slug'), str) or not job['slug'].strip():
        errors.append('invalid episode slug')
    episode = job.get('episode')
    if type(episode) is not int or episode < 1:
        errors.append(f'{slug}: invalid episode number')
    runtime = job.get("runtime_target_sec")
    if type(runtime) is not int or not 300 <= runtime <= 600:
        errors.append(f"{slug}: runtime outside 300..600")
    if job.get("kind") != "long": errors.append(f"{slug}: main bank item must be long")
    if type(job.get('fps')) is not int or job.get("fps") != 30: errors.append(f"{slug}: fps must be 30")
    if type(job.get('audio_hz')) is not int or job.get("audio_hz") != 44100: errors.append(f"{slug}: audio must be 44100 Hz")
    cast = job.get('cast')
    if not isinstance(cast, list) or any(not isinstance(name, str) or not name.strip() for name in cast):
        errors.append(f'{slug}: invalid cast')
        cast = []
    if type(episode) is int and episode < 12 and not CORE.issubset(set(cast)):
        errors.append(f"{slug}: core trio missing")
    beats = job.get('story_beats')
    if not isinstance(beats, list) or any(not isinstance(beat, str) for beat in beats):
        errors.append(f'{slug}: invalid story beats')
        beats = []
    missing = REQUIRED_BEATS - set(beats)
    if missing: errors.append(f"{slug}: missing beats {','.join(sorted(missing))}")
    acts = job.get("acts", [])
    ratios = ([a.get('end_ratio') if isinstance(a, dict) else None for a in acts]
              if isinstance(acts, list) else [])
    if (len(ratios) < 3
            or any(type(value) not in (int, float) or not 0 < value <= 1 for value in ratios)
            or any(left >= right for left, right in zip(ratios, ratios[1:]))
            or ratios[-1:] != [1.0]):
        errors.append(f"{slug}: invalid act progression")
    packaging = job.get("packaging", {})
    if not isinstance(packaging, dict):
        errors.append(f'{slug}: invalid packaging')
        packaging = {}
    for field in ("title_hypothesis", "curiosity_gap", "thumbnail_lead", "thumbnail_conflict"):
        value = packaging.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{slug}: packaging {field} missing")
    if type(packaging.get("focal_elements")) is not int or not 1 <= packaging["focal_elements"] <= 3:
        errors.append(f"{slug}: thumbnail must have 1-3 focal elements")
    if job.get("approval") not in ("not_approved", "approved"):
        errors.append(f"{slug}: explicit approval state required")
    return errors


def validate_season(jobs: list[dict[str, Any]], window: int = 3) -> list[str]:
    errors: list[str] = []
    if not isinstance(jobs, list) or not jobs or any(not isinstance(job, dict) for job in jobs):
        return ['invalid season episode list']
    if type(window) is not int or window < 1:
        return ['invalid season balance window']
    # Reuse episode checks before sorting/hashing nested caller-provided values.
    for job in jobs:
        errors.extend(validate_episode(job))
        owner = job.get('payoff_owner')
        if not isinstance(owner, str) or not owner.strip():
            errors.append('invalid payoff owner')
    if errors:
        return errors
    slugs = [j['slug'] for j in jobs]
    if len(slugs) != len(set(slugs)): errors.append("duplicate episode slug")
    episodes = [j['episode'] for j in jobs]
    if len(episodes) != len(set(episodes)): errors.append("duplicate episode number")
    if episodes != sorted(episodes): errors.append("episodes not sorted")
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
    required = {"silhouette", "motive", "flaw", "dialogue_rhythm", "comedic_engine", "relationships", "season_arc", "competence", "vulnerability", "performance_modes", "costume_identity"}
    chars = data.get('characters') if isinstance(data, dict) else None
    if not isinstance(chars, dict):
        return ['invalid character registry']
    silhouettes = []
    for name in ("Khattri", "Rocky", "Golu", "Rahul", "Simran", "Bunty", "Staff"):
        character = chars.get(name)
        if not isinstance(character, dict):
            errors.append(f'{name}: invalid character record')
            continue
        missing = required - set(character)
        if missing: errors.append(f"{name}: character fields missing {','.join(sorted(missing))}")
        silhouette = character.get('silhouette')
        if not isinstance(silhouette, str) or not silhouette.strip():
            errors.append(f'{name}: invalid silhouette')
        elif name in CORE:
            silhouettes.append(silhouette)
    if len(set(silhouettes)) != 3: errors.append("core silhouettes must be distinct")
    return errors


def validate_continuity(data: dict[str, Any], episodes: set[int]) -> list[str]:
    errors: list[str] = []
    ids: set[str] = set()
    threads = data.get('threads') if isinstance(data, dict) else None
    if not isinstance(threads, list):
        return ['invalid continuity thread list']
    for thread in threads:
        if not isinstance(thread, dict):
            errors.append('invalid continuity thread')
            continue
        tid = thread.get("id")
        if not isinstance(tid, str) or not tid.strip() or len(tid) > 128:
            errors.append('invalid continuity id')
            tid = '?'
        elif tid in ids:
            errors.append('duplicate continuity id')
        else:
            ids.add(tid)
        opened = thread.get('opened_episode')
        if type(opened) is not int or opened not in episodes:
            errors.append(f"{tid}: opened episode not registered")
        payoff = thread.get("expected_payoff_episode")
        if payoff is not None and (type(payoff) is not int or payoff not in episodes):
            errors.append(f"{tid}: payoff episode not registered")
        if thread.get("status") not in ("open", "carried", "paid", "retired", "planned"):
            errors.append(f"{tid}: invalid continuity status")
    return errors


def validate_pipeline(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ['invalid pipeline object']
    stages = data.get('stages')
    if not isinstance(stages, list) or any(not isinstance(stage, str) for stage in stages):
        errors.append('invalid pipeline stages')
        stages = []
    elif len(stages) != len(set(stages)):
        errors.append('duplicate pipeline stage')
    for stage in ("character_animation", "lip_sync", "technical_qc", "human_story_qc", "owner_approval"):
        if stage not in stages: errors.append(f"pipeline stage missing: {stage}")
    delivery = data.get("required_delivery", {})
    if (not isinstance(delivery, dict)
            or type(delivery.get('fps')) is not int or delivery.get('fps') != 30
            or type(delivery.get('audio_hz')) is not int or delivery.get('audio_hz') != 44100):
        errors.append("pipeline delivery DNA drift")
    lip_sync = data.get('lip_sync')
    if not isinstance(lip_sync, dict) or lip_sync.get('required') is not True:
        errors.append("lip sync must be required")
    return errors

def validate_creative_system(constitution: dict[str, Any], agents: dict[str, Any], references: dict[str, Any],
                             lab: dict[str, Any], visual: dict[str, Any], voice: dict[str, Any],
                             learning: dict[str, Any], policy: dict[str, Any], brand: dict[str, Any],
                             room: dict[str, Any], battle: dict[str, Any], audio: dict[str, Any],
                             localization: dict[str, Any], owner_lock: dict[str, Any],
                             reality_board: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    ambition = constitution.get("ambition", {})
    if "never a view guarantee" not in ambition.get("scale_language", ""):
        errors.append("100M ambition must explicitly reject a view guarantee")
    rejects = " ".join(constitution.get("hard_rejects", [])).lower()
    for phrase in ("copied", "voice imitation", "random twist", "regional accent", "self-awarded"):
        if phrase not in rejects: errors.append(f"creative hard reject missing: {phrase}")
    khattri = constitution.get("khattri_lock", {})
    if "owner's fictionalized" not in khattri.get("identity", ""):
        errors.append("Khattri owner-inspired fiction lock missing")
    if "not compulsory" not in khattri.get("position", ""):
        errors.append("Khattri anti-favoritism lock missing")
    agent_ids = {item.get("id") for item in agents.get("agents", [])}
    required_agents = {"showrunner", "character_director", "comedy_room", "retention_engineer",
                       "originality_guard", "policy_rights", "red_team", "final_editor",
                       "animation_director", "sound_director", "continuity_editor",
                       "localization_accessibility_editor", "production_coordinator"}
    if missing := required_agents - agent_ids:
        errors.append(f"creative agents missing: {','.join(sorted(missing))}")
    if len(agents.get("agents", [])) < 22: errors.append("creative room must contain at least 22 specialized roles")
    if not references.get("transformation_test") or references.get("fail_rule") is None:
        errors.append("reference transformation gate missing")
    limits = lab.get("count", {})
    if limits.get("minimum") != 100 or limits.get("maximum") != 200:
        errors.append("battle exploration must be locked to 100..200")
    if lab.get("score", {}).get("perfect_score_allowed") is not False:
        errors.append("battle lab must reject self-awarded perfect scores")
    if "static slideshow presented as final animation" not in visual.get("reject", []):
        errors.append("visual bible must reject static slideshow delivery")
    if "no celebrity/creator impersonation" not in voice.get("rights", []):
        errors.append("voice impersonation guard missing")
    state = learning.get("current_state", {})
    if not state.get("owner_analytics_available") and state.get("view_prediction_enabled"):
        errors.append("view prediction enabled without owner analytics")
    if "strike-proof" not in policy.get("rule", ""):
        errors.append("policy matrix must reject strike-proof claims")
    if "trademark" not in " ".join(brand.get("clearance_before_final_lock", [])).lower():
        errors.append("Toonbaazi trademark clearance gate missing")
    exact_name="TOONBAAZI ULTIMATE EXTREME GOD TIER"
    if brand.get("master_brand") != exact_name or brand.get("production_system_name") != exact_name or brand.get("public_brand_name") != "Toonbaazi":
        errors.append("internal production-system and public Toonbaazi naming boundary missing")
    naming_rule=brand.get("naming_rule","").lower()
    if "channel control" not in naming_rule or "clearance" not in naming_rule or "repository canon" not in naming_rule:
        errors.append("Toonbaazi live rename control/clearance truth gate missing")
    if owner_lock.get("canonical_name") != exact_name or owner_lock.get("status") != "owner_direction_locked":
        errors.append("owner creative direction lock missing or renamed")
    khattri_lock=constitution.get("khattri_lock",{})
    if "owner humiliation" not in khattri_lock.get("dignity_rule","").lower() or "celebrity" not in khattri_lock.get("aura_rule","").lower():
        errors.append("Khattri dignity/original-aura lock missing")
    board_score=reality_board.get("scorecard",{})
    categories=board_score.get("categories",[])
    if sum(row.get("points",0) for row in categories) != 100 or board_score.get("maximum") != 100:
        errors.append("Reality Check Board final-readiness score does not total 100")
    required_board={"red_team","originality_guard","policy_rights","character_director","final_editor"}
    if not required_board.issubset(set(reality_board.get("independence",{}).get("members",[]))):
        errors.append("Reality Check Board mandatory independent members missing")
    if reality_board.get("release_ready") is not False or board_score.get("current_score") is not None:
        errors.append("Reality Check Board must remain unscored/fail-closed without candidate evidence")
    if room.get("battle_digest") != battle.get("candidate_digest"):
        errors.append("EP01 room status points to a different battle digest")
    if room.get("selection") is not None and room.get("status") == "room_review_required":
        errors.append("EP01 candidate selected before room review")
    if "unlicensed commercial music" not in audio.get("reject", []):
        errors.append("audio rights rejection missing")
    if "accurate timed subtitles" not in localization.get("requirements", []):
        errors.append("timed subtitle requirement missing")
    if "Machine translation alone" not in localization.get("truth", ""):
        errors.append("human localization review lock missing")
    return errors

def validate_evaluation_system(evaluation: dict[str, Any], protocol: dict[str, Any], language: dict[str, Any], board: dict[str, Any], anticipation: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    scorecards=evaluation.get("separate_scorecards",[])
    required={"reference_intake_100","idea_treatment_100","khattri_dignity_and_aura_100","dialogue_comedy_language_100","script_100","performance_100","visual_animation_100","packaging_100","anticipation_and_return_100","final_readiness_100"}
    ids={row.get("id") for row in scorecards}
    if not required.issubset(ids): errors.append("layered creative scorecards missing")
    for row in scorecards:
        dimensions=row.get("dimensions")
        if dimensions is not None and sum(dimensions.values()) != 100:
            errors.append(f"creative scorecard does not total 100: {row.get('id')}")
    passes=protocol.get("passes",[])
    if len(passes) != 14 or len({row.get("id") for row in passes}) != len(passes):
        errors.append("adversarial review must contain fourteen unique passes")
    if "identical checks" not in protocol.get("truth",""):
        errors.append("adversarial review must reject confidence from identical reruns")
    levels=language.get("levels",{})
    if set(levels) != {"L0","L1","L2","L3","L4"}:
        errors.append("language intensity levels are incomplete")
    rejects=" ".join(language.get("hard_rejects",[])).lower()
    for phrase in ("protected-trait slur","owner-directed humiliation","celebrity/film dialogue imitation"):
        if phrase not in rejects: errors.append(f"language hard reject missing: {phrase}")
    shorthand=language.get("owner_shorthand_interpretation","")
    if "broad intensity" not in shorthand or "literal quota" not in shorthand:
        errors.append("owner profanity shorthand interpretation missing")
    if board.get("evaluation_system") != "evaluation-system.json" or board.get("adversarial_review_protocol") != "adversarial-review-protocol.json" or board.get("language_bible") != "language-bible.json":
        errors.append("Reality Check Board is not linked to layered evaluation contracts")
    if sum(anticipation.get("scorecard_100",{}).values()) != 100:
        errors.append("anticipation scorecard does not total 100")
    if "No script can guarantee" not in anticipation.get("truth","") or "current episode conflict resolves" not in " ".join(anticipation.get("hard_gates",[])):
        errors.append("earned anticipation truth or satisfaction gate missing")
    return errors

def validate_team_accountability(team: dict[str, Any], ledger: dict[str, Any], governance: dict[str, Any], board: dict[str, Any], agents: dict[str, Any], discovery: dict[str, Any], orchestration: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if sum(team.get("task_scorecard_100",{}).values()) != 100:
        errors.append("team task scorecard does not total 100")
    if team.get("current_execution_score") is not None:
        errors.append("team execution was scored without task receipts")
    actual={row.get("id") for row in agents.get("agents",[])}
    mandatory=set(team.get("mandatory_final_roles",[]))
    members=set(board.get("independence",{}).get("members",[]))
    if not mandatory.issubset(actual) or not mandatory.issubset(members):
        errors.append("mandatory team accountability roles missing")
    cap=ledger.get("evidence_cap")
    for row in ledger.get("entries",[]):
        if row.get("raw_score") != sum(row.get("scores",{}).values()) or row.get("reported_score") != min(row.get("raw_score",0),cap or 0):
            errors.append(f"reference intake score math invalid: {row.get('id')}")
    if ledger.get("evidence_level") != "owner_mentioned_intent_plus_repository_abstraction_only" or cap != 60:
        errors.append("reference intake evidence cap or level is dishonest")
    checks=governance.get("checks",[])
    if governance.get("scope") != "governance_readiness_only" or governance.get("score") != sum(row.get("points",0) for row in checks if row.get("passed")) or governance.get("maximum") != 100 or governance.get("creative_execution_score") is not None:
        errors.append("Reality Board governance audit scope or score is invalid")
    if governance.get("score") != 100:
        errors.append("Reality Board defined governance controls are incomplete")
    if board.get("team_accountability") != "team-accountability-system.json" or board.get("reference_intake_ledger") != "reference-intake-ledger.json" or board.get("governance_audit") != "reality-board-structure-audit.json":
        errors.append("Reality Check Board is not linked to team/reference governance")
    domains=discovery.get("discovery_domains",[]);backlog=discovery.get("research_backlog",[])
    if len(domains) < 14 or {row.get("id") for row in domains} != {row.get("domain") for row in backlog} or any(row.get("status") != "pending_lawful_multi_source_research" for row in backlog):
        errors.append("reference discovery domains/backlog are incomplete or falsely researched")
    if "does not need to list every famous actor" not in discovery.get("answer_to_owner","") or "does not claim" not in discovery.get("truth",""):
        errors.append("reference discovery owner/truth contract missing")
    prohibited=" ".join(orchestration.get("coordinator_may_not",[])).lower()
    if "self-award" not in prohibited or "manufacture" not in prohibited or "satisfaction" not in orchestration.get("satisfaction_rule","").lower():
        errors.append("executive orchestration self-approval/evidence boundary missing")
    if board.get("reference_discovery") != "reference-discovery-policy.json" or board.get("executive_orchestration") != "executive-orchestration-charter.json":
        errors.append("Reality Check Board is not linked to discovery/orchestration contracts")
    return errors

def validate_completeness(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    rows = data.get("capabilities", [])
    ids = [row.get("id") for row in rows]
    if len(ids) != len(set(ids)): errors.append("duplicate completeness capability")
    required = {"owner_inspired_khattri_privacy", "ensemble_agency_and_balance",
                "dark_comedy_policy_safety", "copyright_and_reference_transformation",
                "animation_and_lip_sync", "title_thumbnail_tournament",
                "leakage_resistant_backtest", "anti_mess_change_control",
                "release_rights_owner_approval"}
    if missing := required - set(ids): errors.append(f"completeness capabilities missing: {','.join(sorted(missing))}")
    allowed = set(data.get("states", []))
    for row in rows:
        if row.get("state") not in allowed: errors.append(f"{row.get('id')}: invalid completeness state")
        if not row.get("evidence"): errors.append(f"{row.get('id')}: evidence note missing")
    return errors

def validate_episode_package(root: Path, bank: dict[str, Any], manifest: dict[str, Any],
                             battle: dict[str, Any], room: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    base = root / "toonbaazi/production/episodes/tb-s01e01"
    required = ("source-provenance.json", "showrunner-decision.json", "scene-board.json",
                "script-v1.md", "performance-plan.json", "visual-plan.json",
                "packaging-v1.json", "review-status.json", "dialogue-cues-v1.json",
                "source-compatibility.json")
    for name in required:
        if not (base / name).is_file(): errors.append(f"EP01 package missing: {name}")
    if errors: return errors
    provenance = load(base / "source-provenance.json")
    decision = load(base / "showrunner-decision.json")
    board = load(base / "scene-board.json")
    review = load(base / "review-status.json")
    episode = next((j for j in bank.get("jobs", []) if j.get("slug") == "tb-s01e01"), {})
    source = next((x for x in manifest.get("sources", []) if x.get("role") == "long_form_master"), {})
    foundation = provenance.get("foundation", {})
    if foundation.get("drive_id") != source.get("drive_id") or foundation.get("sha256") != source.get("sha256"):
        errors.append("EP01 provenance does not match locked long-form source")
    if decision.get("selected_candidate") != room.get("selection"):
        errors.append("EP01 room and showrunner selection differ")
    candidate_ids = {x.get("candidate_id") for x in battle.get("shortlist", [])}
    if decision.get("selected_candidate") not in candidate_ids:
        errors.append("EP01 showrunner selection is not in battle shortlist")
    scenes = board.get("scenes", [])
    if not scenes or scenes[0].get("start") != 0 or scenes[-1].get("end") != board.get("runtime_seconds"):
        errors.append("EP01 scene board does not span full runtime")
    for left, right in zip(scenes, scenes[1:]):
        if left.get("end") != right.get("start"): errors.append("EP01 scene board has a gap or overlap")
    if board.get("runtime_seconds") != episode.get("runtime_target_sec"):
        errors.append("EP01 board and registry runtime differ")
    if {x.get("beat") for x in scenes} != REQUIRED_BEATS:
        errors.append("EP01 scene board does not cover each required beat exactly")
    script = (base / "script-v1.md").read_text(encoding="utf-8")
    if len(script.split()) < 900: errors.append("EP01 script is too thin for long-form table read")
    for marker in ("S01", "S10", "PYAAR, WI-FI AUR DHOKHA"):
        if marker not in script.upper(): errors.append(f"EP01 script marker missing: {marker}")
    cues=load(base/"dialogue-cues-v1.json");cue_rows=cues.get("cues",[])
    script_digest=hashlib.sha256(script.encode()).hexdigest()
    if cues.get("source_sha256") != script_digest:errors.append("EP01 dialogue cues are stale against script")
    if cues.get("cue_count") != len(cue_rows) or cues.get("scenes") != len({row.get("scene") for row in cue_rows}):
        errors.append("EP01 dialogue cue counts are inconsistent")
    if {row.get("scene") for row in cue_rows} != {row.get("id") for row in scenes}:
        errors.append("EP01 dialogue cues do not cover every current scene")
    if len({row.get("id") for row in cue_rows}) != len(cue_rows) or any(not row.get("dialogue") for row in cue_rows):
        errors.append("EP01 dialogue cue IDs or text are invalid")
    if any(row.get("recording_state") != "not_recorded" or row.get("rights_state") != "unverified" for row in cue_rows):
        errors.append("EP01 dialogue planning cannot claim recording or rights evidence")
    compatibility=load(base/"source-compatibility.json");current=compatibility.get("current_derivative",{});locked=compatibility.get("locked_drive_foundation",{});reuse=compatibility.get("compatibility",{})
    board_source=next((x for x in manifest.get("sources",[]) if x.get("role")=="ep01_scene_board_v2"),{})
    cue_source=next((x for x in manifest.get("sources",[]) if x.get("role")=="ep01_dialogue_cues"),{})
    if current.get("runtime_seconds") != board.get("runtime_seconds") or current.get("scenes") != len(scenes) or current.get("dialogue_cues") != len(cue_rows):
        errors.append("EP01 current derivative compatibility facts drifted")
    if locked.get("scene_board_drive_id") != board_source.get("drive_id") or locked.get("scene_board_sha256") != board_source.get("sha256") or locked.get("dialogue_cues_drive_id") != cue_source.get("drive_id") or locked.get("dialogue_cues_sha256") != cue_source.get("sha256"):
        errors.append("EP01 locked source compatibility facts drifted")
    if any(reuse.get(key) is not False for key in ("scene_timing_reusable","dialogue_timing_reusable","old_voice_clips_directly_reusable")):
        errors.append("EP01 incompatible legacy timing/audio was marked reusable")
    if review.get("release_ready") is not False or review.get("checks", {}).get("owner_story_approval") != "not-approved":
        errors.append("EP01 draft must remain fail-closed before owner approval")
    ultimate = base / "ultimate-battle"
    source_audit = load(ultimate / "source-audit.json")
    treatments = load(ultimate / "treatments.json")
    comparison = load(ultimate / "comparison.json")
    original = next((x for x in manifest.get("sources", []) if x.get("role") == "ep01_original_script_visual_draft"), {})
    if source_audit.get("owner_original", {}).get("script_drive_id") != original.get("drive_id"):
        errors.append("Ultimate battle does not point to the locked owner EP01 script")
    if len(treatments.get("treatments", [])) < 20:
        errors.append("Ultimate battle must compare at least 20 genuine treatments")
    treatment_ids = [x.get("id") for x in treatments.get("treatments", [])]
    if len(treatment_ids) != len(set(treatment_ids)):
        errors.append("Ultimate battle treatment IDs are not unique")
    for filename in ("version-a-foundation-perfected.md", "version-b-event-level.md"):
        text = (ultimate / filename).read_text(encoding="utf-8")
        if len(text.split()) < 900: errors.append(f"Ultimate battle script too thin: {filename}")
    result = comparison.get("room_result", {})
    if result.get("winner_on_paper") not in ("version_a", "version_b") or result.get("winner_final") is not None:
        errors.append("Ultimate battle must recommend on paper but keep final winner evidence-gated")
    preflight=load(ultimate/"version-b-preflight-v1.json")
    candidate=ultimate/preflight.get("candidate_file","")
    candidate_hash=hashlib.sha256(candidate.read_bytes()).hexdigest() if candidate.is_file() else None
    score=preflight.get("idea_treatment_score",{})
    if preflight.get("candidate") != "version_b" or preflight.get("active_production_revision_sha256") != candidate_hash:
        errors.append("Selected Version B preflight is stale or points to the wrong active script")
    if preflight.get("active_production_revision_score") is not None or preflight.get("score_transfer_to_active_revision") is not False:
        errors.append("Historical Version B score was transferred to the changed active revision")
    if score.get("raw_comparative_score") != sum(values.get("version_b",0) for values in comparison.get("dimensions",{}).values()):
        errors.append("Version B raw comparative score drifted")
    if score.get("reported_score") != min(score.get("raw_comparative_score",0),score.get("evidence_cap",0)) or score.get("evidence_cap") != 84:
        errors.append("Version B page-only evidence cap is invalid")
    if preflight.get("promotion") != "table_read_candidate_not_final_winner" or preflight.get("release_ready") is not False:
        errors.append("Version B page preflight falsely promotes final readiness")
    bridge=load(ultimate/"season-bridge-v1.json");anticipation=bridge.get("page_only_anticipation_score",{})
    if bridge.get("source_candidate") != "version_b" or bridge.get("status") != "candidate_bridge_not_owner_approved_canon":
        errors.append("EP01 season bridge source or approval state is invalid")
    if not bridge.get("episode_1",{}).get("resolved_promise") or not bridge.get("episode_1",{}).get("future_hook"):
        errors.append("EP01 season bridge must resolve the episode before its hook")
    if anticipation.get("reported") != min(anticipation.get("raw",0),anticipation.get("evidence_cap",0)) or anticipation.get("evidence_cap") != 84:
        errors.append("EP01 anticipation page-evidence cap is invalid")
    if "not evidence that viewers will wait" not in bridge.get("truth",""):
        errors.append("EP01 season bridge must reject audience-return guarantees")
    return errors

def audit(root: Path) -> dict[str, Any]:
    dna = load(root / "toonbaazi/series-canon.json")
    bank = load(root / "toonbaazi/episodes.json")
    manifest = load(root / "toonbaazi/dna/drive-source-manifest.json")
    characters = load(root / "toonbaazi/characters.json")
    continuity = load(root / "toonbaazi/production/continuity-ledger.json")
    pipeline = load(root / "toonbaazi/production/pipeline.json")
    constitution = load(root / "toonbaazi/creative-constitution.json")
    agents = load(root / "toonbaazi/creative-agents.json")
    references = load(root / "toonbaazi/reference-lessons.json")
    lab = load(root / "toonbaazi/production/battle-lab.json")
    visual = load(root / "toonbaazi/production/visual-bible.json")
    voice = load(root / "toonbaazi/production/voice-bible.json")
    learning = load(root / "toonbaazi/production/learning-loop.json")
    policy = load(root / "toonbaazi/production/policy-matrix.json")
    ep01_battle = load(root / "toonbaazi/development/tb-s01e01-battle.json")
    brand = load(root / "toonbaazi/brand.json")
    room = load(root / "toonbaazi/development/tb-s01e01-room-status.json")
    completeness = load(root / "toonbaazi/production/completeness-matrix.json")
    audio = load(root / "toonbaazi/production/audio-bible.json")
    localization = load(root / "toonbaazi/production/localization-accessibility.json")
    owner_lock = load(root / "toonbaazi/owner-creative-lock.json")
    reality_board = load(root / "toonbaazi/production/reality-check-board.json")
    evaluation = load(root / "toonbaazi/production/evaluation-system.json")
    review_protocol = load(root / "toonbaazi/production/adversarial-review-protocol.json")
    language_bible = load(root / "toonbaazi/production/language-bible.json")
    anticipation = load(root / "toonbaazi/production/anticipation-bible.json")
    team_accountability = load(root / "toonbaazi/production/team-accountability-system.json")
    reference_ledger = load(root / "toonbaazi/production/reference-intake-ledger.json")
    governance_audit = load(root / "toonbaazi/production/reality-board-structure-audit.json")
    reference_discovery = load(root / "toonbaazi/production/reference-discovery-policy.json")
    executive_orchestration = load(root / "toonbaazi/production/executive-orchestration-charter.json")
    jobs = bank.get("jobs", [])
    ep01_package_digest = tree_digest(root / "toonbaazi/production/episodes/tb-s01e01")
    groups = {
        "drive_sources": validate_drive_manifest(manifest),
        "series_canon": validate_named_canon(dna),
        "characters": validate_characters(characters),
        "season": validate_season(jobs),
        "continuity": validate_continuity(continuity, {j.get("episode") for j in jobs}),
        "pipeline": validate_pipeline(pipeline),
        "creative_system": validate_creative_system(constitution, agents, references, lab, visual, voice, learning, policy, brand, room, ep01_battle, audio, localization, owner_lock, reality_board),
        "evaluation_system": validate_evaluation_system(evaluation, review_protocol, language_bible, reality_board, anticipation),
        "team_accountability": validate_team_accountability(team_accountability, reference_ledger, governance_audit, reality_board, agents, reference_discovery, executive_orchestration),
        "ep01_battle": validate_battle(ep01_battle),
        "completeness": validate_completeness(completeness),
        "ep01_package": validate_episode_package(root, bank, manifest, ep01_battle, room),
    }
    errors = [error for values in groups.values() for error in values]
    return {
        "ok": not errors, "errors": errors, "groups": groups,
        "episodes": len(bank.get("jobs", [])),
        "drive_sources": len(manifest.get("sources", [])),
        "ep01_package_digest": ep01_package_digest,
        "canon_digest": hashlib.sha256(
            json.dumps({"dna": dna, "bank": bank, "manifest": manifest, "characters": characters,
                        "continuity": continuity, "pipeline": pipeline, "constitution": constitution,
                        "agents": agents, "references": references, "lab": lab, "visual": visual,
                        "voice": voice, "learning": learning, "policy": policy, "brand": brand, "room": room,
                        "ep01_battle": ep01_battle, "completeness": completeness, "audio": audio,
                        "localization": localization, "owner_lock": owner_lock,
                        "reality_board": reality_board, "evaluation": evaluation,
                        "review_protocol": review_protocol, "language_bible": language_bible,
                        "anticipation": anticipation, "team_accountability": team_accountability,
                        "reference_ledger": reference_ledger, "governance_audit": governance_audit,
                        "reference_discovery": reference_discovery, "executive_orchestration": executive_orchestration,
                        "ep01_package_digest": ep01_package_digest}, sort_keys=True).encode()
        ).hexdigest(),
    }
