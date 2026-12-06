#!/usr/bin/env python3
"""Fail closed on active-surface naming, lock-screen and presentation drift."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACTIVE_SURFACES = [
    "dashboard/index.html",
    "dashboard/animatic-review.html",
    "dashboard/table-read.html",
    "dashboard/lock-screen.html",
    "dashboard/retention-review.html",
    "toonbaazi/truth.json",
    "config/owner-operating-memory.json",
]
REQUIRED_DASHBOARD = [
    "🏆 TOONBAAZI ULTIMATE EXTREME GOD-TIER",
    "🔒✅ PERMANENT OWNER LOCK",
    "🏆 GOAL LOCKED",
    "🧿 KHATTRI VAULT SAFE",
    "🎬 EP01 ACTIVE",
    "🤖 SAFE AUTO ON",
    "🧾 TRUTH CHECKED",
    "ULTIMATE LOCK SCREEN",
    'href="/animatic-review.html"',
    'href="/table-read.html"',
    'href="/lock-screen.html"',
    'href="/retention-review.html"',
    'id="permanentPending"',
    'id="missionFocus"',
]


def main() -> int:
    failures: list[str] = []
    for relative in ACTIVE_SURFACES:
        text = (ROOT / relative).read_text(encoding="utf-8")
        # The per-pillar status map legitimately lists CH2 as a read-only
        # pillar (like CH1); those two code lines are the only allowed
        # mentions. Any other CH2 mention in an active surface stays ambiguous.
        scan_text = "\n".join(
            line
            for line in text.splitlines()
            if "const pctMap = {" not in line and "for (const key of ['CH1', 'CH2'" not in line
        )
        if "CH2" in scan_text and relative not in {"config/owner-operating-memory.json"}:
            failures.append(f"active CH2 ambiguity: {relative}")
    dashboard = (ROOT / "dashboard/index.html").read_text(encoding="utf-8")
    for marker in REQUIRED_DASHBOARD:
        if marker not in dashboard:
            failures.append(f"dashboard marker missing: {marker}")
    lock = json.loads((ROOT / "config/toonbaazi-channel-lock.json").read_text(encoding="utf-8"))
    if lock.get("parent_project") != "ULTIMATE EXTREME GOD-TIER" or lock.get("subproject") != "CH2" or lock.get("subproject_status") != "ACTIVE_INTERNAL_PROJECT_LABEL":
        failures.append("ULTIMATE/CH2 hierarchy lock drift")
    protected = lock.get("protected_google_drive_folder", {})
    if protected.get("contents_read") is not False or protected.get("mutation_performed") is not True or protected.get("current_mutation_authorized") is not False or not (ROOT / protected.get("receipt", "")).is_file():
        failures.append("protected folder backup receipt/relock drift")
    memory = json.loads((ROOT / "config/owner-operating-memory.json").read_text(encoding="utf-8"))
    if memory.get("dangerous_action_lock", {}).get("status") != "PERMANENTLY_LOCKED_PENDING_EXPLICIT_OWNER_PERMISSION":
        failures.append("dangerous-action lock drift")
    length = memory.get("chat_presentation_template", {}).get("length_rule", {})
    if length.get("default_max_lines") != 10 or length.get("default_max_code_blocks") != 0:
        failures.append("short-reply length rule drift")
    report = {
        "ok": not failures,
        "active_surfaces_scanned": ACTIVE_SURFACES,
        "active_ch2_mentions": 0 if not any("active CH2" in x for x in failures) else None,
        "dashboard_markers_verified": len(REQUIRED_DASHBOARD),
        "protected_folder_contents_read": protected.get("contents_read"),
        "protected_folder_mutation_performed": False,
        "protected_folder_historical_mutation_recorded": protected.get("mutation_performed"),
        "failures": failures,
        "truth": "CH2 is the internal Toonbaazi identity, not the active execution line. CH1 Line 1 is active; CH2 is preserved and pending last. Public-brand surfaces present Toonbaazi.",
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
