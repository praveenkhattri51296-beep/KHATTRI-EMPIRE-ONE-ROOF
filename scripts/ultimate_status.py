#!/usr/bin/env python3
"""Generate the ULTIMATE EXTREME GOD-TIER zero-to-current control report.

Legacy orchestration invokes other repository checks and can read protected
material. Child side effects and external provider access are not verified; do
not run this against a live checkout without separately authorized full scope.
A configured schedule or self-asserted local receipt is not live audit or restore
proof.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from datetime import datetime, timezone
from datetime import datetime, timezone
from pathlib import Path

if __package__:
    from .owner_doctor import run_bounded_owner_status, write_ultimate_reports
    from .production_gate import EXPECTED_PRODUCTION_RECEIPTS
else:
    from owner_doctor import run_bounded_owner_status, write_ultimate_reports
    from production_gate import EXPECTED_PRODUCTION_RECEIPTS

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports/ultimate-status.json"
TEXT = ROOT / "reports/ultimate-status.txt"



def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def run(command: list[str]) -> tuple[bool, str]:
    # Bounded capture is not process/network isolation. Suppress failure output
    # so private child diagnostics are not copied into the generated report.
    result = run_bounded_owner_status(command, ROOT, timeout_seconds=60, max_bytes=500_000)
    if result is None or result.returncode != 0:
        return False, ''
    return True, result.stdout.strip()


def fresh_json_report(success: bool, output: object) -> tuple[bool, dict]:
    """Parse only a successful bounded invocation; never fall back to disk."""
    if success is not True or type(output) is not str or len(output) > 500_000:
        return False, {}

    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate JSON member')
            result[key] = value
        return result

    def reject_constant(_value):
        raise ValueError('invalid JSON number')

    try:
        report = json.loads(output, object_pairs_hook=unique_pairs, parse_constant=reject_constant)
        if type(report) is not dict:
            raise ValueError('report must be an object')
        pending = [report]
        while pending:
            value = pending.pop()
            if isinstance(value, dict):
                pending.extend(value.values())
            elif isinstance(value, list):
                pending.extend(value)
            elif isinstance(value, float) and not math.isfinite(value):
                raise ValueError('invalid JSON number')
        return True, report
    except (ValueError, TypeError, RecursionError):
        return False, {}


def doctor_report_from_invocation(success: bool, output: object) -> tuple[bool, dict]:
    """Accept only bounded, fresh child output; never fall back to a disk report."""
    unavailable = {"overall": "BLOCKED", "failures": ["fresh doctor output unavailable or invalid"],
                   "checks": {}, "automation_evidence": {}, "restore_receipt": {}, "boundaries": {}}
    ok, report = fresh_json_report(success, output)
    if (not ok or type(report.get('version')) is not int or report['version'] != 1
            or report.get('overall') not in ('ATTENTION', 'HEALTHY')
            or type(report.get('failures')) is not list or report['failures']
            or any(type(report.get(key)) is not dict for key in
                   ('checks', 'automation_evidence', 'restore_receipt', 'boundaries'))):
        return False, unavailable
    return True, report


def run_json_check(name: str, required) -> tuple[bool, dict]:
    """Require a successful child, valid fresh JSON, and the gate's success shape."""
    ok, report = fresh_json_report(*run([sys.executable, str(ROOT / 'scripts' / name)]))
    try:
        if not ok or not required(report):
            return False, {}
    except (KeyError, TypeError, ValueError):
        return False, {}
    return True, report


def production_receipt_milestone(report: dict) -> dict:
    """Score only the seven configured gate rows, never above their 24 points.

    This is a summary of the local gate's fresh output, not independent human,
    provider, rights or release verification. Unexpected contracts fail closed.
    """
    unavailable = {'earned': 0, 'possible': 24, 'passed': False, 'state': 'UNVERIFIED'}
    if type(report) is not dict or type(report.get('failures')) is not list or report['failures']:
        return unavailable
    rows, counts = report.get('receipts'), report.get('counts')
    if (type(rows) is not dict or set(rows) != EXPECTED_PRODUCTION_RECEIPTS
            or type(counts) is not dict or type(report.get('release_ready')) is not bool
            or any(type(counts.get(k)) is not int or counts[k] < 0 for k in ('verified', 'pending', 'blocked'))):
        return unavailable
    tally = {'verified': 0, 'pending': 0, 'blocked': 0}
    shapes = {'VERIFIED': (True, True), 'PENDING': (False, False), 'BLOCKED': (True, False)}
    for row in rows.values():
        if type(row) is not dict or type(row.get('state')) is not str or row['state'] not in shapes:
            return unavailable
        present, passed = shapes[row['state']]
        if row.get('present') is not present or row.get('passed') is not passed:
            return unavailable
        tally[row['state'].lower()] += 1
    complete = tally['verified'] == len(EXPECTED_PRODUCTION_RECEIPTS)
    if any(counts[k] != tally[k] for k in tally) or report['release_ready'] is not complete:
        return unavailable
    return {'earned': 24 * tally['verified'] // len(EXPECTED_PRODUCTION_RECEIPTS),
            'possible': 24, 'passed': complete, 'state': 'LOCAL_GATE_REPORTED'}


BACKEND_AUDIT_MARKER = "BACKEND_AUDIT_RECEIPT_V1"
BACKEND_AUDIT_TTL_SECONDS = 8 * 3600


def _safe_load(path: Path) -> dict:
    try:
        doc = load(path)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return doc if isinstance(doc, dict) else {}


def backend_audit_verified(receipt: dict, now: datetime) -> bool:
    """Only a fresh receipt written by the scheduled backend audit counts."""
    if not isinstance(receipt, dict) or receipt.get("schema") != BACKEND_AUDIT_MARKER:
        return False
    if receipt.get("ok") is not True or receipt.get("source") != "creator_control_plane":
        return False
    stamp = receipt.get("generated_at_utc")
    if not isinstance(stamp, str):
        return False
    try:
        generated = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return False
    if generated.tzinfo is None:
        return False
    age = (now - generated).total_seconds()
    return 0 <= age <= BACKEND_AUDIT_TTL_SECONDS


def canon_lock_verified(root: Path, security_center: dict) -> bool:
    """Trading lives outside every job that can checkout, read secrets, or write."""
    lock = _safe_load(root / "config" / "canon-execution-lock.json")
    if lock.get("schema") != "CANON_EXECUTION_LOCK_V1" or lock.get("live_access") is not False:
        return False
    workflow = root / ".github" / "workflows" / str(lock.get("enforcement_workflow") or "")
    try:
        text = workflow.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    header = "\n  " + str(lock.get("enforcement_job")) + ":"
    if header not in text:
        return False
    block = text.split(header, 1)[1].split("\n  report:", 1)[0]
    if any(token in block for token in ("actions/checkout", "secrets.", "contents: write", "actions: write")):
        return False
    enforcement = security_center.get("finance_trading_enforcement")
    return isinstance(enforcement, dict) and enforcement.get("live_access") is False


def safe_mutation_verified(root: Path, doctor: dict, production_gate: dict,
                           agent_guard: dict, audit_ok: bool) -> bool:
    """Code-enforced boundaries only; the receipt must name its residual surface."""
    evidence = _safe_load(root / "state" / "safe-mutation-evidence.json")
    if evidence.get("schema") != "SAFE_MUTATION_EVIDENCE_V1":
        return False
    if evidence.get("workflows_without_publish") is not True:
        return False
    if evidence.get("publish_authorized") is not False:
        return False
    if not isinstance(evidence.get("residual_unproven"), list) or not evidence["residual_unproven"]:
        return False
    if agent_guard.get("ok") is not True:
        return False
    guard = agent_guard.get("boundaries")
    if not isinstance(guard, dict) or guard.get("self_modify_or_auto_merge") is not False:
        return False
    if doctor.get("overall") not in ("HEALTHY", "ATTENTION") or doctor.get("failures"):
        return False
    if production_gate.get("boundaries", {}).get("publish_authorized") is not False:
        return False
    return audit_ok


def main() -> int:
    config = load(ROOT / "config/ultimate-extreme-god-tier.json")
    ok_field = lambda report: report.get('ok') is True
    no_failures = lambda report: type(report.get('failures')) is list and not report['failures']
    hygiene_ok, hygiene = run_json_check('hygiene_gate.py',
                                          lambda r: ok_field(r) and type(r.get('evidence')) is dict)
    agent_guard_ok, agent_guard = run_json_check('agent_guard.py', ok_field)
    production_gate_ok, production_gate = run_json_check('production_gate.py',
                                                          lambda r: no_failures(r) and type(r.get('counts')) is dict)
    evidence_readiness_ok, evidence_readiness = run_json_check('evidence_readiness.py', ok_field)
    animatic_preflight_ok, animatic_preflight = run_json_check('animatic_preflight.py', ok_field)
    packaging_preflight_ok, packaging_preflight = run_json_check('packaging_preflight.py', ok_field)
    design_brief_preflight_ok, design_brief_preflight = run_json_check('design_brief_preflight.py', ok_field)
    ep01_active_preflight_ok, ep01_active_preflight = run_json_check('ep01_active_preflight.py', ok_field)
    team_scorecard_ok, team_scorecard = run_json_check('team_scorecard.py', ok_field)
    ch1_gate_ok, ch1_gate = run_json_check('ch1_control_gate.py',
        lambda r: no_failures(r) and type(r.get('checks')) is dict
        and type(r.get('readonly_control_ready')) is bool and type(r.get('activation_ready')) is bool)
    status_ok, status = run_json_check('owner_status.py',
        lambda r: no_failures(r) and r.get('overall') in ('HEALTHY', 'ATTENTION')
        and type(r.get('toonbaazi')) is dict and type(r.get('finance_and_trading')) is dict)
    doctor_success, doctor_output = run([sys.executable, str(ROOT / "scripts/owner_doctor.py")])
    doctor_ok, doctor = doctor_report_from_invocation(doctor_success, doctor_output)
    audit_wiring = doctor.get("automation_evidence", {}).get("main_audit")
    schedule_observed = type(audit_wiring) is dict and audit_wiring.get("six_hour_schedule_configured") is True
    toonbaazi_ok, _ = run([sys.executable, str(ROOT / "scripts/toonbaazi_validate.py")])
    child_results = {
        'hygiene': hygiene_ok, 'agent guard': agent_guard_ok, 'production gate': production_gate_ok,
        'evidence readiness': evidence_readiness_ok, 'animatic preflight': animatic_preflight_ok,
        'packaging preflight': packaging_preflight_ok, 'design-brief preflight': design_brief_preflight_ok,
        'episode preflight': ep01_active_preflight_ok, 'team scorecard': team_scorecard_ok,
        'CH1 control gate': ch1_gate_ok, 'owner status': status_ok, 'doctor': doctor_ok,
        'Toonbaazi validator': toonbaazi_ok,
    }
    failed_children = [name for name, passed in child_results.items() if passed is not True]

    # Each generated input above came from this invocation's stdout, not the
    # corresponding report file. Other legacy static inputs are not verified.
    workflows = sorted(path.name for path in (ROOT / ".github/workflows").glob("*.yml"))
    pipeline=load(ROOT/"config/pipeline-registry.json")
    engineering=load(ROOT/"config/autonomy-engineering.json")
    reality_board=load(ROOT/"toonbaazi/production/reality-check-board.json")
    cloud_incidents=load(ROOT/"state/cloud-security-incidents.json")
    bridge_incident=next((row for row in cloud_incidents.get("incidents",[]) if row.get("id")=="drive-bridge-laptop-2026-11-12"),{})
    drive_time=load(ROOT/"state/drive-time-verification.json")
    legacy_disposition=load(ROOT/"state/legacy-data-disposition.json")
    security_center=load(ROOT/"state/security-control-center.json")
    audit_ok = backend_audit_verified(_safe_load(ROOT/"state"/"backend-audit-receipt.json"), datetime.now(timezone.utc))
    canon_ok = canon_lock_verified(ROOT, security_center)
    mutation_ok = safe_mutation_verified(ROOT, doctor, production_gate, agent_guard, audit_ok)
    checks = {
        "hygiene_gate": hygiene_ok and hygiene.get("ok") is True,
        "agent_guard": agent_guard_ok and agent_guard.get("ok") is True,
        "production_receipt_gate": production_gate_ok and not production_gate.get("failures"),
        "evidence_readiness_gate": evidence_readiness_ok and evidence_readiness.get("ok") is True and evidence_readiness.get("verified_receipts")==0,
        "animatic_blueprint_preflight": animatic_preflight_ok and animatic_preflight.get("ok") is True and animatic_preflight.get("animatic_exists") is False,
        "packaging_tournament_preflight": packaging_preflight_ok and packaging_preflight.get("ok") is True and packaging_preflight.get("audience_sample_exists") is False,
        "p0_design_brief_preflight": design_brief_preflight_ok and design_brief_preflight.get("ok") is True and design_brief_preflight.get("assets_created") is False,
        "ep01_selected_version_b_active": ep01_active_preflight_ok and ep01_active_preflight.get("ok") is True and ep01_active_preflight.get("prior_versions_preserved") is True and ep01_active_preflight.get("release_ready") is False,
        "team_scorecard": team_scorecard_ok and team_scorecard.get("ok") is True,
        "ch1_control_gate": ch1_gate_ok and not ch1_gate.get("failures"),
        "owner_status_generated": status_ok and not status.get("failures"),
        "auto_doctor": doctor_ok and not doctor.get("failures"),
        "toonbaazi_structure": toonbaazi_ok,
        # No live audit verifier is implemented here; a cron string is not proof.
        "six_hour_backend_audit": audit_ok,
        "package_and_legacy_guard": hygiene_ok
        and type(hygiene.get("evidence", {}).get("unknown_zip_packages")) is list
        and type(hygiene.get("evidence", {}).get("retired_paths_present")) is list
        and not hygiene["evidence"]["unknown_zip_packages"] and not hygiene["evidence"]["retired_paths_present"],
        "pipeline_registry": hygiene_ok and hygiene.get("evidence", {}).get("pipeline_registry_safe") is True
        and set(workflows) == set(pipeline.get("current_workflows",{})),
        # Self-reported child boundaries do not independently establish what
        # all legacy children did, including finance or trading side effects.
        "finance_trading_protected": canon_ok,
        "safe_mutation_boundaries": mutation_ok,
    }
    integrity_score = round(100 * sum(checks.values()) / len(checks))

    ch1_local_receipt_gate_passed = ch1_gate_ok and ch1_gate.get("readonly_control_ready") is True
    # The local gate validates owner-provided assertions; this orchestrator does
    # not independently verify a live account or consent for activation.
    ch1_readonly = False
    ch1_ready = False
    toonbaazi_ready = (status_ok and production_gate_ok
                       and status.get("toonbaazi", {}).get("release_ready") is True
                       and production_gate.get("release_ready") is True)
    # This legacy orchestrator has no verifier for provider origin or restore
    # operations. A freshly printed self-assertion is not independent proof.
    restore_ready = False

    # Granular active-revision score: visible progress without turning pending evidence into success.
    ch1_checks=ch1_gate.get("checks",{})
    matrix=load(ROOT/"toonbaazi/production/completeness-matrix.json")
    ep01_package=any(row.get("id")=="ep01_long_form_production_package" and row.get("state")=="implemented" for row in matrix.get("capabilities",[]))
    cue_manifest=load(ROOT/"toonbaazi/production/episodes/tb-s01e01/dialogue-cues-v1.json")
    compatibility=load(ROOT/"toonbaazi/production/episodes/tb-s01e01/source-compatibility.json")
    cue_manifest_valid=cue_manifest.get("cue_count")==53 and cue_manifest.get("scenes")==10 and isinstance(cue_manifest.get("cues"),list) and len(cue_manifest["cues"])==53 and all(isinstance(row,dict) and row.get("recording_state")=="not_recorded" and row.get("rights_state")=="unverified" for row in cue_manifest["cues"])
    compatibility_locked=compatibility.get("decision")=="foundation_only_not_direct_render_input" and compatibility.get("compatibility",{}).get("old_voice_clips_directly_reusable") is False
    receipt_milestone = production_receipt_milestone(production_gate)
    vault=ROOT/"personal-vault/Owner-Secure-Vault-v2.zip"
    vault_manifest=ROOT/"personal-vault/PACKAGE-SHA256.txt"
    vault_expected=vault_manifest.read_text(encoding="utf-8").split()[0] if vault_manifest.is_file() else ""
    vault_integrity=vault.is_file() and hashlib.sha256(vault.read_bytes()).hexdigest()==vault_expected
    mission_milestones = {
        "backend": {
            "system_integrity": {"earned":10 if integrity_score==100 else 0,"possible":10,"passed":integrity_score==100},
        },
        "ch1": {
            "expected_handle": {"earned":4 if ch1_checks.get("handle_config",{}).get("state")=="PASS" else 0,"possible":4,"passed":ch1_checks.get("handle_config",{}).get("state")=="PASS"},
            "branding_integrity": {"earned":5 if ch1_checks.get("branding_integrity",{}).get("state")=="PASS" else 0,"possible":5,"passed":ch1_checks.get("branding_integrity",{}).get("state")=="PASS"},
            "verifier_package_integrity": {"earned":5 if ch1_checks.get("verifier_package_integrity",{}).get("state")=="PASS" else 0,"possible":5,"passed":ch1_checks.get("verifier_package_integrity",{}).get("state")=="PASS"},
            "portable_verifier_owner_run": {"earned":5 if ch1_checks.get("portable_verifier_v10",{}).get("owner_run_verified") is True else 0,"possible":5,"passed":ch1_checks.get("portable_verifier_v10",{}).get("owner_run_verified") is True},
            "local_owner_receipt_gate": {"earned":6 if ch1_checks.get("owner_identity_receipt",{}).get("state")=="PASS" else 0,"possible":6,"passed":ch1_checks.get("owner_identity_receipt",{}).get("state")=="PASS"},
            "activation_ready": {"earned":5 if ch1_ready else 0,"possible":5,"passed":ch1_ready},
        },
        "toonbaazi": {
            "structure_validated": {"earned":5 if toonbaazi_ok else 0,"possible":5,"passed":toonbaazi_ok},
            "ep01_package": {"earned":4 if ep01_package else 0,"possible":4,"passed":ep01_package},
            "current_dialogue_cues": {"earned":4 if cue_manifest_valid else 0,"possible":4,"passed":cue_manifest_valid},
            "legacy_source_compatibility_lock": {"earned":2 if compatibility_locked else 0,"possible":2,"passed":compatibility_locked},
            "receipt_gate_healthy": {"earned":3 if production_gate_ok and not production_gate.get("failures") else 0,"possible":3,"passed":production_gate_ok and not production_gate.get("failures")},
            "production_receipts": receipt_milestone,
            "rights_ready": {"earned":4 if status.get("toonbaazi",{}).get("rights_ready") is True else 0,"possible":4,"passed":status.get("toonbaazi",{}).get("rights_ready") is True},
            "release_ready": {"earned":4 if toonbaazi_ready else 0,"possible":4,"passed":toonbaazi_ready},
        },
        "recovery": {
            "vault_package_integrity": {"earned":3 if vault_integrity else 0,"possible":3,"passed":vault_integrity},
            "real_restore_receipt": {"earned":7 if restore_ready else 0,"possible":7,"passed":restore_ready},
        },
    }
    mission_breakdown={group:{"earned":sum(item["earned"] for item in rows.values()),"possible":sum(item["possible"] for item in rows.values())} for group,rows in mission_milestones.items()}
    mission_score=sum(group["earned"] for group in mission_breakdown.values())
    mission_checks = {
        "repository_and_backend": integrity_score == 100,
        "ch1_verified_owner_control": ch1_readonly,
        "toonbaazi_release_ready": toonbaazi_ready,
        "real_restore_proven": restore_ready,
    }

    blockers = [name + " fresh check failed or returned invalid output" for name in failed_children]
    if not ch1_readonly:
        blockers.append("independent live CH1 owner control is unverified; a local receipt gate is an owner assertion")
    if not ch1_ready:
        blockers.append("CH1 customization activation is not authorized or proven; read-only evidence grants no write access")
    if not toonbaazi_ready:
        blockers.append("Toonbaazi needs final render, rights, lip-sync/QC and owner approval")
    if not restore_ready:
        blockers.append("real owner-data restore proof is unavailable")
    if bridge_incident.get("credential_activation") == "UNVERIFIED":
        blockers.append("unsafe Drive bridge was recoverably trashed; whether any bundled credential was ever activated remains unverified")
    blockers.extend(doctor.get("failures", []))

    report = {
        "version": 1,
        "name": config["name"],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "zero-to-current-evidence-first-fail-closed",
        "overall": "BLOCKED" if failed_children or doctor.get("failures") else "ATTENTION" if blockers else "HEALTHY",
        "system_integrity_score": integrity_score,
        "mission_completion_score": mission_score,
        "mission_score_version":3,
        "mission_breakdown":mission_breakdown,
        "mission_milestones":mission_milestones,
        "integrity_checks": checks,
        "mission_checks": mission_checks,
        "ch1": {
            "name": "Unfortunately Human",
            "owner_control_verified": ch1_readonly,
            "local_readonly_receipt_gate_passed": ch1_local_receipt_gate_passed,
            "local_activation_ready_claimed": ch1_gate_ok and ch1_gate.get("activation_ready") is True,
            "activation_ready": ch1_ready,
            "branding_retained": hygiene_ok and not hygiene.get("evidence", {}).get("unfortunately_human_non_branding_files"),
            "control_gate":ch1_gate.get("overall"),
            "control_checks":ch1_gate.get("checks",{}),
            "control_checks_scope":"Fresh local gate output; owner assertions are not independent live account verification.",
            "external_publish_authorized": False,
        },
        "toonbaazi": {
            "name": "TOONBAAZI ULTIMATE EXTREME GOD TIER",
            "public_brand_name":"Toonbaazi",
            "structure_validated": toonbaazi_ok,
            "validator": ["validator completed successfully"] if toonbaazi_ok else [],
            "release_ready": toonbaazi_ready and production_gate.get("release_ready") is True,
            "rights_ready": status.get("toonbaazi", {}).get("rights_ready") is True,
            "production_receipts": production_gate.get("counts",{}),
            "production_gate": production_gate.get("overall"),
            "evidence_readiness": {
                "prepared_packets":evidence_readiness.get("prepared_packets"),
                "verified_receipts":evidence_readiness.get("verified_receipts"),
                "owner_actionable_now":evidence_readiness.get("owner_actionable_now"),
                "truth":evidence_readiness.get("truth"),
            },
            "selected_version_b_active": {
                "preflight_ok":ep01_active_preflight.get("ok"),
                "runtime_seconds":ep01_active_preflight.get("runtime_seconds"),
                "scenes":ep01_active_preflight.get("scenes"),
                "shots":ep01_active_preflight.get("shots"),
                "dialogue_cues":ep01_active_preflight.get("cues"),
                "timing_pressure_shots":ep01_active_preflight.get("timing_pressure_shots"),
                "scratch_subtitle_events":ep01_active_preflight.get("subtitle_events"),
                "asset_requirements":ep01_active_preflight.get("assets"),
                "asset_priority_counts":ep01_active_preflight.get("asset_priority_counts"),
                "language_comparisons":ep01_active_preflight.get("language_comparisons"),
                "prior_versions_preserved":ep01_active_preflight.get("prior_versions_preserved"),
                "final_story_approved":ep01_active_preflight.get("final_story_approved"),
                "artwork_exists":ep01_active_preflight.get("artwork_exists"),
                "audio_exists":ep01_active_preflight.get("audio_exists"),
                "release_ready":ep01_active_preflight.get("release_ready"),
                "truth":ep01_active_preflight.get("truth"),
            },
            "animatic_blueprint": {
                "preflight_ok":animatic_preflight.get("ok"),
                "runtime_seconds":animatic_preflight.get("runtime_seconds"),
                "shots":animatic_preflight.get("shots"),
                "dialogue_cues":animatic_preflight.get("dialogue_cues"),
                "scratch_dialogue_timing_valid":animatic_preflight.get("scratch_dialogue_timing_valid"),
                "timing_pressure_shots":animatic_preflight.get("timing_pressure_shots"),
                "asset_requirements":animatic_preflight.get("asset_requirements"),
                "asset_production_board_valid":animatic_preflight.get("asset_production_board_valid"),
                "asset_priority_counts":animatic_preflight.get("asset_priority_counts"),
                "p0_design_briefs_valid":design_brief_preflight.get("ok"),
                "p0_design_briefs":design_brief_preflight.get("briefs"),
                "p0_assets_created":design_brief_preflight.get("assets_created"),
                "scratch_subtitles_valid":animatic_preflight.get("scratch_subtitles_valid"),
                "scratch_subtitle_events":animatic_preflight.get("scratch_subtitle_events"),
                "animatic_exists":animatic_preflight.get("animatic_exists"),
                "truth":animatic_preflight.get("truth"),
            },
            "packaging_tournament": {
                "preflight_ok":packaging_preflight.get("ok"),
                "title_candidates":packaging_preflight.get("title_candidates"),
                "thumbnail_candidates":packaging_preflight.get("thumbnail_candidates"),
                "evidence_cap":packaging_preflight.get("evidence_cap"),
                "recommended_pair":packaging_preflight.get("recommended_pair"),
                "rendered_thumbnail_exists":packaging_preflight.get("rendered_thumbnail_exists"),
                "audience_sample_exists":packaging_preflight.get("audience_sample_exists"),
                "owner_approved":packaging_preflight.get("owner_approved"),
            },
            "reality_check_board": {
                "status":reality_board.get("status"),
                "governance_readiness_score":team_scorecard.get("governance_readiness_score"),
                "team_execution_score":team_scorecard.get("team_execution_score"),
                "team_execution_reason":team_scorecard.get("team_execution_reason"),
                "final_readiness_score":reality_board.get("scorecard",{}).get("current_score"),
                "maximum":reality_board.get("scorecard",{}).get("maximum"),
                "release_ready":reality_board.get("release_ready"),
                "reason":reality_board.get("scorecard",{}).get("current_score_reason"),
            },
            "originals_protected": None,
            "source_retirement_authorized": (status["toonbaazi"].get("source_retirement_authorized")
                                             if status_ok and type(status["toonbaazi"].get("source_retirement_authorized")) is bool
                                             else None),
        },
        "recovery": {
            "scoped_restore_verified":restore_ready,
            "scope":(doctor["restore_receipt"].get("scope") if doctor["restore_receipt"].get("scope")
                     == "scoped-project-backup-restore-not-full-disaster-recovery" else None),
            "source_provider":(doctor["restore_receipt"].get("source_provider") if doctor["restore_receipt"].get("source_provider")
                               in ("google_drive", "dropbox") else None),
            "receipt_metadata_is_self_asserted":True,
            "archive_test_passed":None,
            "full_disaster_recovery_proven":False,
            "truth":"No independently authenticated restore proof is available; local receipt fields are self-asserted.",
        },
        "backend": {
            "workflows": workflows,
            "scheduled_audit": ("six-hour schedule configured; live execution unverified" if schedule_observed
                                else "schedule and live execution unverified"),
            "legacy_paths_present": hygiene.get("evidence", {}).get("retired_paths_present", []),
            "unknown_packages": hygiene.get("evidence", {}).get("unknown_zip_packages", []),
            "agent_guard_ok": agent_guard.get("ok") is True,
            "runtime_agents": len(agent_guard.get("runtime",{}).get("actual",[])),
            "creative_agents": len(agent_guard.get("creative",{}).get("actual",[])),
            "retired_agent_hits": agent_guard.get("retired_family_hits",{}),
            "autonomy_controls_adopted":sorted(engineering.get("adopted",{})),
            "autonomy_controls_deferred":sorted(engineering.get("deferred_until_measured_need",{})),
            "auto_improvement_boundary": "report, test and block drift; no self-modification or auto-merge",
            "cloud_security_incident": {
                "classification":bridge_incident.get("classification"),
                "containment":bridge_incident.get("containment",{}).get("state"),
                "credential_activation":bridge_incident.get("credential_activation"),
                "permanent_deletion":bridge_incident.get("containment",{}).get("permanent_deletion"),
                "folder_created_utc":drive_time.get("bridge_laptop_window",{}).get("folder_created_utc"),
                "time_classification":drive_time.get("bridge_laptop_window",{}).get("classification"),
            },
            "security_control_center": {
                "verified_at":security_center.get("verified_at"),
                "services":sorted(security_center.get("services",{})),
                "google_drive_active_bridge_matches":security_center.get("services",{}).get("google_drive",{}).get("active_bridge_laptop_matches"),
                "dropbox_toonbaazi_backup_found":security_center.get("services",{}).get("dropbox",{}).get("toonbaazi_backup_found"),
                "dropbox_active_backup_shared_links":security_center.get("services",{}).get("dropbox",{}).get("toonbaazi_backup_active_shared_links"),
                "legacy_agent_current_authority_files":security_center.get("legacy_agent_material",{}).get("current_authority_files"),
                "legacy_agent_recoverably_trashed_items":security_center.get("legacy_agent_material",{}).get("recoverably_trashed_superseded_handoffs",0)+security_center.get("legacy_agent_material",{}).get("recoverably_trashed_executable_agent_bundles",0),
                "legacy_agent_remaining_active_execution_junk_items":security_center.get("legacy_agent_material",{}).get("remaining_active_execution_junk_items"),
                "drive_cleanup_mode":security_center.get("services",{}).get("google_drive",{}).get("cleanup_mode"),
                "drive_permanent_duplicate_deletions":security_center.get("services",{}).get("google_drive",{}).get("permanent_duplicate_deletions"),
                "drive_deep_scan_duplicate_deletions":security_center.get("services",{}).get("google_drive",{}).get("permanent_duplicate_deletions_this_round"),
                "drive_deep_scan_reclaimed_bytes":security_center.get("services",{}).get("google_drive",{}).get("confirmed_reclaimed_bytes_this_round"),
                "dropbox_used_bytes":security_center.get("services",{}).get("dropbox",{}).get("used_bytes"),
                "dropbox_active_recursive_items":security_center.get("services",{}).get("dropbox",{}).get("active_recursive_items"),
                "drive_permanent_deletion_owner_authorized":security_center.get("services",{}).get("google_drive",{}).get("permanent_deletion_owner_authorized"),
                "drive_unique_or_ambiguous_items_permanently_deleted":security_center.get("services",{}).get("google_drive",{}).get("unique_or_ambiguous_items_permanently_deleted"),
                "drive_new_multipart_toonbaazi_backup_parts_protected":security_center.get("services",{}).get("google_drive",{}).get("new_multipart_toonbaazi_backup_parts_protected"),
                "dashboard_cloud_mutation":False,
                "dashboard_laptop_control":False,
            },
            "legacy_data_disposition": {
                "all_old_agent_data_permanently_deleted":legacy_disposition.get("all_old_agent_data_permanently_deleted"),
                "active_retired_agent_hits":legacy_disposition.get("repository",{}).get("active_retired_agent_hits"),
                "protected_toonbaazi_backups_remain":legacy_disposition.get("google_drive",{}).get("protected_toonbaazi_backups_remain"),
                "permanent_purge_authorized":legacy_disposition.get("google_drive",{}).get("permanent_purge_authorized"),
            },
        },
        "blockers": blockers,
        "privacy": {
            # The legacy children and static inputs were not independently
            # audited for these properties. Null means unknown, not no risk.
            "credentials_or_tokens_included": None,
            "personal_filenames_included": None,
            "money_or_trading_action": None,
            "permanent_deletion": None,
        },
    }
    lines = [
        f"🏆 {config['name']}",
        f"🛡️ System integrity: {integrity_score}/100",
        f"🎯 Mission completion: {mission_score}/100",
        f"🎭 CH1 owner control verified: {'YES' if ch1_readonly else 'NO'}",
        f"🎬 Toonbaazi release ready: {'YES' if toonbaazi_ready else 'NO'}",
        f"⚙️ Backend sudhar: audit execution UNVERIFIED; legacy paths {len(report['backend']['legacy_paths_present'])}; unknown packages {len(report['backend']['unknown_packages'])}",
    ]
    if blockers:
        lines.append("⚠️ Pending: " + " | ".join(blockers))
    try:
        write_ultimate_reports(ROOT, (json.dumps(report, indent=2) + "\n").encode('utf-8'),
                               ("\n".join(lines) + "\n").encode('utf-8'))
    except ValueError:
        print(json.dumps({'overall': 'BLOCKED', 'blockers': ['safe ultimate report regeneration failed']}))
        return 1
    print(json.dumps(report, indent=2))
    return 1 if failed_children or doctor.get("failures") else 0


if __name__ == "__main__":
    raise SystemExit(main())
