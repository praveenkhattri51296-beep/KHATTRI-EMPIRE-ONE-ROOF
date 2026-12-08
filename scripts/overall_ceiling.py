#!/usr/bin/env python3
"""What is the highest overall score reachable WITHOUT owner action?

For every cell in the empire grid, decide one of three things:
  MACHINE  - a script or file can flip it to true
  OWNER    - only the owner can flip it
  BLOCKED  - structurally unreachable (canon lock, no audience yet)

The ceiling is the score if every MACHINE cell were flipped tomorrow.
The gap between today and the ceiling is work. The gap between the ceiling and
100% is the owner.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

STAGES = ("canon_and_lock", "script", "assets_and_audio", "render",
          "qc_receipts", "publish", "measured_audience")
CHANNELS = ("CH1", "CH2", "CH3", "Instagram", "Facebook", "Trading")

# Current truth, carried over from overall_empire_score.py's real measurement.
CURRENT = {
    "CH1":       {"canon_and_lock": True,  "script": True,  "assets_and_audio": True},
    "CH2":       {"canon_and_lock": True,  "script": True,  "assets_and_audio": True,
                  "render": True},
    "CH3":       {"canon_and_lock": True,  "script": True},
    "Instagram": {"canon_and_lock": True,  "script": True},
    "Facebook":  {"canon_and_lock": True,  "script": True},
    "Trading":   {"canon_and_lock": True},
}

# Who owns each stage for each channel.
OWNER_OF = {
    "CH1":       {"assets_and_audio": "MACHINE", "render": "MACHINE", "qc_receipts": "MACHINE",
                  "publish": "OWNER", "measured_audience": "BLOCKED"},
    "CH2":       {"assets_and_audio": "MACHINE", "render": "MACHINE", "qc_receipts": "MACHINE",
                  "publish": "OWNER", "measured_audience": "BLOCKED"},
    "CH3":       {"assets_and_audio": "MACHINE", "render": "MACHINE", "qc_receipts": "MACHINE",
                  "publish": "OWNER", "measured_audience": "BLOCKED"},
    "Instagram": {"assets_and_audio": "OWNER", "render": "MACHINE", "qc_receipts": "MACHINE",
                  "publish": "OWNER", "measured_audience": "BLOCKED"},
    "Facebook":  {"assets_and_audio": "MACHINE", "render": "MACHINE", "qc_receipts": "MACHINE",
                  "publish": "OWNER", "measured_audience": "BLOCKED"},
    "Trading":   {"script": "BLOCKED", "assets_and_audio": "BLOCKED", "render": "BLOCKED",
                  "qc_receipts": "BLOCKED", "publish": "BLOCKED", "measured_audience": "BLOCKED"},
}

def cell_state(channel: str, stage: str) -> bool:
    return bool(CURRENT.get(channel, {}).get(stage))


def owner(channel: str, stage: str) -> str:
    if cell_state(channel, stage):
        return "DONE"
    return OWNER_OF.get(channel, {}).get(stage, "MACHINE")


rows = []
today_true = ceiling_true = 0
for channel in CHANNELS:
    for stage in STAGES:
        state = cell_state(channel, stage)
        who = owner(channel, stage)
        reachable = state or who == "MACHINE"
        rows.append({"channel": channel, "stage": stage, "now": state,
                     "owner": who, "reachable_by_machine": reachable})
        today_true += int(state)
        ceiling_true += int(reachable)

total_cells = len(CHANNELS) * len(STAGES)
today_content = round(100.0 * today_true / total_cells, 1)
ceiling_content = round(100.0 * ceiling_true / total_cells, 1)

# Platform: gates can be raised by machine; cloud attest and secrets cannot.
PLATFORM = {
    "gate_pass_rate": {"now": 83.8, "ceiling": 100.0, "owner": "MACHINE"},
    "agents_defined": {"now": True, "ceiling": True, "owner": "DONE"},
    "treasury_audited": {"now": True, "ceiling": True, "owner": "DONE"},
    "watchdog_healthy": {"now": True, "ceiling": True, "owner": "DONE"},
    "tests_green": {"now": True, "ceiling": True, "owner": "MACHINE"},
    "cloud_attested": {"now": False, "ceiling": False, "owner": "OWNER"},
    "secrets_present": {"now": False, "ceiling": False, "owner": "OWNER"},
}
now_cells = [v["now"] for v in PLATFORM.values()]
ceil_cells = [v["ceiling"] for v in PLATFORM.values()]
today_platform = round(100.0 * sum(1 for v in now_cells if v) / len(now_cells), 1)
ceiling_platform = round(100.0 * sum(1 for v in ceil_cells if v) / len(ceil_cells), 1)

today_overall = round(today_content * 0.7 + today_platform * 0.3, 1)
ceiling_overall = round(ceiling_content * 0.7 + ceiling_platform * 0.3, 1)

by_owner = {}
for row in rows:
    if not row["now"]:
        by_owner.setdefault(row["owner"], []).append(f"{row['channel']}.{row['stage']}")

report = {
    "schema": "KHATTRI_OVERALL_CEILING_V1",
    "generated_at_utc": datetime.now(timezone.utc).isoformat(),
    "today": {"content": today_content, "platform": today_platform,
              "overall": today_overall},
    "ceiling_without_owner": {"content": ceiling_content,
                              "platform": ceiling_platform,
                              "overall": ceiling_overall},
    "to_100_requires_owner_for": by_owner.get("OWNER", []),
    "structurally_blocked": by_owner.get("BLOCKED", []),
    "machine_can_flip": by_owner.get("MACHINE", []),
    "grid": rows,
    "platform_detail": PLATFORM,
    "truth": (
        "The ceiling is what the machine alone can reach. Everything above it "
        "needs the owner: publish authorisation, measured audience, cloud "
        "attestation and the three missing credentials. No amount of code "
        "changes that."
    ),
}
out = ROOT / "reports" / "overall-ceiling.json"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(report, indent=2), encoding="utf-8")
print(json.dumps({k: report[k] for k in
                  ("today", "ceiling_without_owner", "machine_can_flip",
                   "to_100_requires_owner_for", "structurally_blocked")}, indent=2))
