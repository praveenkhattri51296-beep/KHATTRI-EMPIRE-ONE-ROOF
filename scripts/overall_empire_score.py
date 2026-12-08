#!/usr/bin/env python3
"""ONE overall number for the empire, with every cell of the grid visible.

Nothing is estimated. Each cell is read from a real file, a real directory or a
real gate that was executed. A missing file scores zero, never "pending points".
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = sys.executable


def _run(script: str, *args: str, timeout: int = 120) -> dict:
    path = ROOT / "scripts" / script
    if not path.exists():
        return {}
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        done = subprocess.run([PYTHON, "-B", str(path), *args],
                              capture_output=True, text=True, timeout=timeout,
                              cwd=ROOT, env=env)
    except subprocess.TimeoutExpired:
        return {}
    text = done.stdout
    start = text.find("{")
    if start < 0:
        return {}
    try:
        payload = json.loads(text[start:])
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _exists(rel: str) -> bool:
    return (ROOT / rel).exists()


def _count(glob: str) -> int:
    return len([p for p in ROOT.glob(glob) if "__pycache__" not in str(p)])


# Each channel is scored on the same seven stages. A stage is worth 100 points
# of its own; the channel total is the plain mean, so a channel cannot look
# healthy because one stage is exceptional.
STAGES = ("canon_and_lock", "script", "assets_and_audio", "render",
          "qc_receipts", "publish", "measured_audience")

CHANNELS = {
    "CH1": {
        "canon_and_lock": lambda: _exists("channel1-dark-v3/branding"),
        "script": lambda: bool(_run("ch1_workflow_status.py").get("ok")),
        "assets_and_audio": lambda: _count("channel1-dark-v3/**/*.png") > 0,
        "render": lambda: False,
        "qc_receipts": lambda: (_run("ch1_control_gate.py").get("overall") == "READY"),
        "publish": lambda: False,
        "measured_audience": lambda: False,
    },
    "CH2": {
        "canon_and_lock": lambda: _exists("toonbaazi/channel-lock.json") or _exists("config/toonbaazi-channel-lock.json"),
        "script": lambda: _exists("toonbaazi/production/episodes/tb-s01e01/script-v1.md"),
        "assets_and_audio": lambda: (_count("toonbaazi/production/episodes/tb-s01e01/generated-concepts/*.png") > 0
                                     and _count("toonbaazi/production/episodes/tb-s01e01/table-read-samples/*.mp3") > 0),
        "render": lambda: _count("toonbaazi/output/**/*.mp4") > 0,
        "qc_receipts": lambda: (_run("production_gate.py").get("counts", {}).get("verified", 0) > 0),
        "publish": lambda: False,
        "measured_audience": lambda: False,
    },
    "CH3": {
        "canon_and_lock": lambda: _exists("ch3/production/first-asset-manifest.json"),
        "script": lambda: _count("ch3/production/drafts/*.json") > 0,
        "assets_and_audio": lambda: False,
        "render": lambda: False,
        "qc_receipts": lambda: bool(_run("ch3_quality_gate.py").get("ok")),
        "publish": lambda: False,
        "measured_audience": lambda: False,
    },
    "Instagram": {
        "canon_and_lock": lambda: _exists("instagram/production/first-post-manifest.json"),
        "script": lambda: _count("instagram/production/drafts/*") > 0,
        "assets_and_audio": lambda: False,
        "render": lambda: False,
        "qc_receipts": lambda: False,
        "publish": lambda: False,
        "measured_audience": lambda: False,
    },
    "Facebook": {
        "canon_and_lock": lambda: _exists("facebook/production/drafts"),
        "script": lambda: _count("facebook/production/drafts/*") > 0,
        "assets_and_audio": lambda: False,
        "render": lambda: False,
        "qc_receipts": lambda: False,
        "publish": lambda: False,
        "measured_audience": lambda: False,
    },
    "Trading": {
        # Locked by canon. Every stage scores 0 on purpose, except the lock
        # itself which is the one thing that must be true.
        "canon_and_lock": lambda: _exists("config/canon-execution-lock.json"),
        "script": lambda: False,
        "assets_and_audio": lambda: False,
        "render": lambda: False,
        "qc_receipts": lambda: False,
        "publish": lambda: False,
        "measured_audience": lambda: False,
    },
}

# The platform machinery, scored separately from content because it is a
# different kind of work and must not be averaged into content readiness.
PLATFORM = {
    "tests_green": lambda: os.environ.get("EMPIRE_TESTS_GREEN") == "1",
    "gate_pass_rate": lambda: None,
    "agents_defined": lambda: _exists("config/agent-registry.json"),
    "treasury_audited": lambda: bool(_run("sovereign_treasury_ledger.py").get("ok")),
    "watchdog_healthy": lambda: None,
    "cloud_attested": lambda: False,
    "secrets_present": lambda: None,
}


def _gate_rate() -> float:
    names = """hygiene_gate agent_guard control_plane_coverage_gate production_gate
    storage_hygiene_gate autonomy_control_gate unattended_safety_gate canon_continuity_gate
    disaster_recovery_gate recovery_delta_gate archive_provenance_gate season_evolution_lock
    season1_upgrade_lock season2_treatment_lock trinetra_sovereign_mesh_gate
    pillar_security_contract_gate laptop_bridge_contract_gate ch2_control_gate
    ch3_readiness_gate facebook_readiness_gate instagram_readiness_gate
    channel_kit_operations_gate evidence_readiness voice_system_gate
    rights_intake_board_gate originality_review_gate platform_policy_review_gate
    table_read_review_gate animatic_qc_review_gate rights_clearance_gate
    resume_ledger_gate locked_work_ledger snapshot_budget_gate free_local_preflight
    git_transport_preflight sovereign_empire_vault_audit v1_delete_audit""".split()
    passed = 0
    for name in names:
        payload = _run(f"{name}.py", timeout=90)
        if payload.get("ok") is True:
            passed += 1
    return round(100.0 * passed / len(names), 1)


def main() -> int:
    grid: dict[str, dict[str, bool]] = {}
    channel_scores: dict[str, float] = {}
    for channel, checks in CHANNELS.items():
        row = {}
        for stage in STAGES:
            try:
                row[stage] = bool(checks[stage]())
            except Exception:
                row[stage] = False
        grid[channel] = row
        channel_scores[channel] = round(100.0 * sum(row.values()) / len(STAGES), 1)

    platform: dict[str, object] = {}
    platform["tests_green"] = None
    platform["gate_pass_rate"] = _gate_rate()
    platform["agents_defined"] = _exists("config/agent-registry.json")
    platform["treasury_audited"] = bool(_run("sovereign_treasury_ledger.py").get("ok"))
    platform["watchdog_healthy"] = None
    platform["cloud_attested"] = False
    platform["secrets_present"] = None

    # Content readiness is the mean of the six channel scores. This is the
    # number that matters: it counts only things that exist as finished work.
    content = round(sum(channel_scores.values()) / len(channel_scores), 1)

    # Platform readiness counts only the machinery cells that are machine-checkable.
    machine_cells = [v for k, v in platform.items() if v is not None]
    platform_score = round(100.0 * sum(1 for v in machine_cells if v is True) / len(machine_cells), 1)

    overall = round((content * 0.7) + (platform_score * 0.3), 1)

    report = {
        "schema": "KHATTRI_OVERALL_EMPIRE_SCORE_V1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "overall_percent": overall,
        "content_percent": content,
        "platform_percent": platform_score,
        "weights": {"content": 0.7, "platform": 0.3},
        "channel_scores": channel_scores,
        "grid": grid,
        "stages": list(STAGES),
        "platform_detail": platform,
        "truth": (
            "Content is 70% of this number because finished, published work is the "
            "goal; the platform is 30%. A cell is true only when a real file, "
            "directory or executed gate proves it. Nothing is rounded up."
        ),
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
