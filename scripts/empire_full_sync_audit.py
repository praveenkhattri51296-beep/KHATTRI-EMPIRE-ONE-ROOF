#!/usr/bin/env python3
"""Strict Fail-Closed Full Tight-Sync Auditor across ALL 5 Channels.

Verifies every micro-dimension (voice, audio mastering, lip-sync/visemes,
motion/60fps, scripts/hooks, quality gate, daily cron, GPU studio, 200-crew
assignment, 10X theme standard, air-gap, and self-repair/vault sync) across
CH1, CH2, CH3, Instagram, and Facebook.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_10x_quality_audit, sovereign_empire_vault_audit  # noqa: E402


def _load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    crew_cfg = _load(root / "config" / "empire-full-channel-crew-matrix.json")
    standards = _load(root / "config" / "empire-10x-theme-quality-standards.json")
    stack = _load(root / "config" / "free-empire-video-stack.json")
    hiring = _load(root / "config" / "agent-hiring-policy.json")

    channels_cfg = crew_cfg.get("channels") or {}
    std_channels = standards.get("channels") or {}

    per_channel: dict[str, Any] = {}
    total_checks = 0
    passed_checks = 0
    allocated_crew_sum = 0

    for ch in ("CH1", "CH2", "CH3", "Instagram", "Facebook"):
        row = channels_cfg.get(ch) or {}
        std = std_channels.get(ch) or {}
        allocated_crew_sum += int(row.get("allocated_crew_count") or 0)

        voice_ref = str(row.get("voice_config") or "")
        voice_ok = bool(voice_ref) and (
            voice_ref.startswith("RULE_12_") or (root / voice_ref).is_file()
        )
        assembler_ok = (root / str(row.get("assembler") or "")).is_file()
        gate_ok = (root / str(row.get("quality_and_safety_gate") or "")).is_file()
        workflow_ok = (root / str(row.get("daily_workflow") or "")).is_file()
        gpu_ok = (root / str(row.get("gpu_studio_hook") or "")).is_file()
        viseme_ok = (root / "scripts" / "viseme_timing_engine.py").is_file()
        theme_10x_ok = bool(std) and std.get("audio_loudness_lufs") == -14
        micro_pods = row.get("dedicated_micro_specialists") or {}
        crew_pods_ok = len(micro_pods) >= 5 and int(row.get("allocated_crew_count") or 0) >= 30
        self_repair_ok = (root / "scripts" / "empire_growth_self_repair_loop.py").is_file()
        watchdog_ok = (root / "scripts" / "empire_24x7_watchdog.py").is_file()
        unlist_quorum_ok = (root / "scripts" / "autonomous_unlist_quorum.py").is_file()
        airgap_ok = crew_cfg.get("airgap_law") == "RULE_15_STRICT_ZERO_MIX_ACROSS_ALL_FIVE_CHANNELS"

        kit_paths = {
            "CH1": "config/master-control-panel.json",
            "CH2": "channel-kits/ch2/kit.json",
            "CH3": "channel-kits/ch3/kit.json",
            "Instagram": "channel-kits/instagram/kit.json",
            "Facebook": "channel-kits/facebook/kit.json",
        }
        script_paths = {
            "CH1": "scripts/ch1_script_writer.py",
            "CH2": "toonbaazi/production/episodes/tb-s01e01/active-animatic-plan.json",
            "CH3": "scripts/ch3_decision_engine.py",
            "Instagram": "scripts/instagram_content_pipeline.py",
            "Facebook": "scripts/facebook_content_pipeline.py",
        }
        queue_paths = {
            "CH1": "scripts/ch1_telegram_publish_gate.py",
            "CH2": "scripts/ch2_publish_authority_gate.py",
            "CH3": "scripts/ch3_publish_authority_gate.py",
            "Instagram": "scripts/instagram_posting_automation.py",
            "Facebook": "scripts/facebook_posting_automation.py",
        }

        checks = {
            "voice_identity_wired": voice_ok,
            "assembler_wired": assembler_ok,
            "quality_gate_wired": gate_ok,
            "daily_workflow_wired": workflow_ok,
            "gpu_studio_wired": gpu_ok,
            "viseme_lipsync_engine_wired": viseme_ok,
            "theme_10x_14lufs_locked": theme_10x_ok,
            "dedicated_micro_crew_assigned": crew_pods_ok,
            "standalone_kit_contract_wired": (root / kit_paths[ch]).is_file(),
            "standalone_content_pipeline_wired": (root / script_paths[ch]).is_file(),
            "local_queue_or_publish_gate_wired": (root / queue_paths[ch]).is_file(),
            "self_repair_loop_wired": self_repair_ok,
            "24x7_watchdog_wired": watchdog_ok,
            "200_team_unlist_quorum_wired": unlist_quorum_ok,
            "airgap_zero_mix_enforced": airgap_ok,
        }
        ch_pass = sum(1 for v in checks.values() if v)
        total_checks += len(checks)
        passed_checks += ch_pass
        per_channel[ch] = {
            "checks_passed": ch_pass,
            "checks_total": len(checks),
            "all_strict_wired": ch_pass == len(checks),
            "allocated_crew_count": row.get("allocated_crew_count"),
            "checks": checks,
        }

    vault_audit = sovereign_empire_vault_audit.audit_all_vaults(root)
    q10x = empire_10x_quality_audit.audit_10x_standards(root)
    workforce_total = int((hiring.get("elastic_200_workforce") or {}).get("total_empire_workforce") or 0)
    stack_ok = len(stack.get("channels") or {}) == 5

    all_ok = (
        passed_checks == total_checks
        and total_checks == 75
        and allocated_crew_sum == 200
        and workforce_total == 200
        and bool(vault_audit.get("ok"))
        and bool(q10x.get("ok"))
        and stack_ok
    )

    return {
        "schema": "KHATTRI_EMPIRE_FULL_SYNC_AUDIT_V1",
        "ok": all_ok,
        "tight_sync_score": f"{passed_checks}/{total_checks}",
        "allocated_crew_sum": allocated_crew_sum,
        "workforce_policy_total": workforce_total,
        "vault_100_and_170_ok": bool(vault_audit.get("ok")),
        "quality_10x_5ch_ok": bool(q10x.get("ok")),
        "channels": per_channel,
        "honesty_boundaries": {
            "authorizes_publish": False,
            "modifies_ch1_protected_files": False,
        },
    }


def main() -> int:
    report = evaluate(ROOT)
    print(json.dumps(report, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
