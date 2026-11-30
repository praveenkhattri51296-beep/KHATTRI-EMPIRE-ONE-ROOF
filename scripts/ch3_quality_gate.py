#!/usr/bin/env python3
"""CH3 automated quality gate — rejects low-quality/desi-cheap drafts before
any human or notification ever sees them.

This is CH3's own gate, shaped around CH3's own format: a 45-90s vertical
spin-off clip reusing CH2's locked voices (see config/ch3-content-direction.json).
It does not approve anything by itself — `evaluate_asset` only returns pass/
fail plus named reasons, matching the owner's "automatic machine checks, no
rubber-stamp" rule. It reuses CH1's existing fearbait-term/hook-pattern
checks (scripts/ch1_launch_schedule_gate.py) instead of re-implementing that
logic, since the same packaging-safety rule applies to every channel.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MIN_SHOTS = 6  # a 45-90s short needs real cutting, not one static frame
MAX_SHOTS = 40  # above this it is no longer a "short", it is mis-scoped

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
try:
    from scripts.ch1_launch_schedule_gate import YOU_HOOK_RE, fearbait_terms
except ModuleNotFoundError:
    from ch1_launch_schedule_gate import YOU_HOOK_RE, fearbait_terms


def evaluate_asset(asset: dict[str, Any], voice_lock: dict[str, Any] | None = None) -> dict[str, Any]:
    failures: list[str] = []
    if not isinstance(asset, dict):
        return {"ok": False, "failures": ["asset is not an object"]}

    hook = asset.get("hook")
    if not isinstance(hook, str) or not hook.strip():
        failures.append("missing hook line for the first shot")
    elif not YOU_HOOK_RE.search(hook):
        failures.append("hook does not address the viewer directly ('you')")

    for field_name in ("hook", "logline", "caption"):
        value = asset.get(field_name)
        if isinstance(value, str) and fearbait_terms(value):
            failures.append(f"{field_name} contains a banned fear/diagnosis-bait term")

    shots = asset.get("shots")
    if not isinstance(shots, list) or not (MIN_SHOTS <= len(shots) <= MAX_SHOTS):
        failures.append(f"shot count must be {MIN_SHOTS}-{MAX_SHOTS} for CH3's short format")

    voice_roles = asset.get("voice_roles")
    if not isinstance(voice_roles, list) or not voice_roles:
        failures.append("no voice roles declared")
    elif voice_lock is not None:
        cast = voice_lock.get("cast") if isinstance(voice_lock, dict) else None
        for role in voice_roles:
            state = (cast or {}).get(role, {}).get("identity_state") if isinstance(cast, dict) else None
            if state != "OWNER_CONFIRMED_LOCKED":
                failures.append(f"voice role '{role}' is not an owner-confirmed locked identity")

    if asset.get("rights_cleared") is not True:
        failures.append("source assets are not marked rights_cleared")

    return {"ok": not failures, "failures": failures}


def main() -> int:
    if len(sys.argv) < 2:
        print(json.dumps({"ok": False, "failures": ["usage: ch3_quality_gate.py <draft-manifest.json>"]}))
        return 2
    path = Path(sys.argv[1])
    try:
        asset = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "failures": [f"unreadable manifest: {type(exc).__name__}"]}))
        return 2
    voice_lock_path = ROOT / "toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json"
    try:
        voice_lock = json.loads(voice_lock_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        voice_lock = None
    report = evaluate_asset(asset, voice_lock)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
