#!/usr/bin/env python3
"""CH3 automated quality gate — rejects low-quality/desi-cheap drafts before
any human or notification ever sees them.

This is CH3's own gate, shaped around CH3's own decided strategy: a
*disclosed* standalone AI research desk (see
config/ch3-content-direction.json), independent of CH2's IP/voices/rights.
It does not approve anything by itself — `evaluate_asset` only returns pass/
fail plus named reasons, matching the owner's "automatic machine checks, no
rubber-stamp" rule. It reuses CH1's existing fearbait-term/hook-pattern
checks (scripts/content_safety_checks.py) instead of re-implementing that
logic, since the same packaging-safety rule applies to every channel.

Voice and rights evidence come from CH3's own files
(config/ch3-voice-identity.json, config/ch3-asset-rights-ledger.json), never
from CH2's review-status.json or voice-casting-lock.json — CH3 is no longer
structurally dependent on CH2's rights-clearance gate.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RIGHTS_LEDGER_REL = Path("config/ch3-asset-rights-ledger.json")
MIN_SHOTS = 6  # a 45-90s short needs real cutting, not one static frame
MAX_SHOTS = 40  # above this it is no longer a "short", it is mis-scoped
AI_DISCLOSURE_MARKERS = ("ai", "research desk", "generated")
# Synthetic TTS narrators carry no human-actor consent risk the way CH2's
# Drive-recorded actors do, so "a real selection actually happened" is the
# bar here, not CH2's higher "OWNER_CONFIRMED_LOCKED" human-consent bar.
ALLOWED_VOICE_IDENTITY_STATES = ("SYSTEM_SELECTED", "OWNER_CONFIRMED_LOCKED")

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
try:
    from scripts.content_safety_checks import YOU_HOOK_RE, fearbait_terms
    from scripts.ch3_fact_check_gate import evaluate_asset as evaluate_source_evidence
    from scripts.viral_caption_seo_framework import validate_caption_seo_package
except ModuleNotFoundError:
    from content_safety_checks import YOU_HOOK_RE, fearbait_terms
    from ch3_fact_check_gate import evaluate_asset as evaluate_source_evidence
    from viral_caption_seo_framework import validate_caption_seo_package


def rights_ledger_cleared(ledger: Any) -> bool:
    if (
        not isinstance(ledger, dict)
        or ledger.get("schema") != "CH3_ASSET_RIGHTS_LEDGER_V1"
        or ledger.get("channel") != "CH3"
        or ledger.get("all_sources_cleared") is not True
    ):
        return False
    sources = ledger.get("sources")
    if not isinstance(sources, list) or not sources:
        return False
    for row in sources:
        if not isinstance(row, dict):
            return False
        asset_type = row.get("asset_type")
        if (
            not isinstance(asset_type, str) or not asset_type.strip()
            or not isinstance(row.get("source"), str) or not row["source"].strip()
            or not isinstance(row.get("rights_basis"), str) or not row["rights_basis"].strip()
            or row.get("cleared") is not True
        ):
            return False
    return True


def _load_rights_ledger(root: Path) -> dict[str, Any] | None:
    root = Path(root)
    path = root / RIGHTS_LEDGER_REL
    try:
        cursor = root
        for part in RIGHTS_LEDGER_REL.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                return None
        resolved_root = root.resolve()
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(resolved_root) or not resolved.is_file():
            return None
        value = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RuntimeError):
        return None
    return value if isinstance(value, dict) else None


def evaluate_asset(
    asset: dict[str, Any],
    voice_identity: dict[str, Any] | None = None,
    *,
    root: Path = ROOT,
    rights_ledger: dict[str, Any] | None = None,
) -> dict[str, Any]:
    failures: list[str] = []
    if not isinstance(asset, dict):
        return {"ok": False, "failures": ["asset is not an object"]}
    if asset.get("draft_placeholder") is not False:
        failures.append("draft_placeholder must be explicitly false for production-ready CH3 content")
    if asset.get("source_channel") is not None:
        failures.append("CH3 must use its own research/visual sources, not cross-channel assets")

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

    # Disclosure is not optional for CH3's own disclosed-AI persona decision
    # (config/ch3-content-direction.json) — a draft without a visible
    # disclosure marker is rejected outright, it does not quietly ship.
    disclosed = bool(asset.get("disclosed_as_ai") is True)
    logline = asset.get("logline")
    marker_present = isinstance(logline, str) and any(
        marker in logline.casefold() for marker in AI_DISCLOSURE_MARKERS
    )
    if not disclosed or not marker_present:
        failures.append("missing explicit AI/research-desk disclosure in metadata and logline text")

    voice_roles = asset.get("voice_roles")
    if not isinstance(voice_roles, list) or not voice_roles:
        failures.append("no voice roles declared")
    elif not isinstance(voice_identity, dict):
        failures.append("CH3's own voice identity is missing or invalid")
    else:
        host_name = voice_identity.get("host_name")
        voice_id = voice_identity.get("voice_id")
        state = voice_identity.get("identity_state")
        if not isinstance(host_name, str) or not host_name.strip():
            failures.append("CH3 voice identity has no host_name")
        if not isinstance(voice_id, str) or not voice_id.strip():
            failures.append("CH3 voice identity has no registered voice_id")
        if state not in ALLOWED_VOICE_IDENTITY_STATES:
            failures.append(f"CH3 voice identity_state '{state}' is not a real selection")
        for role in voice_roles:
            if role != host_name:
                failures.append(f"voice role '{role}' is not CH3's own registered voice identity")

    evidence_report = evaluate_source_evidence(asset)
    if not evidence_report["ok"]:
        failures.extend(f"source evidence: {failure}" for failure in evidence_report["failures"])
    ledger = rights_ledger if rights_ledger is not None else _load_rights_ledger(Path(root))
    if not rights_ledger_cleared(ledger):
        failures.append("CH3's own exact-source rights ledger is missing, incomplete or not fully cleared")
    if asset.get("rights_cleared") is not True:
        failures.append("draft does not declare rights_cleared")

    if "caption_seo" in asset:
        seo_report = validate_caption_seo_package(
            asset.get("caption_seo"),
            expected_channel="CH3",
            expected_caption=asset.get("caption") if isinstance(asset.get("caption"), str) else None,
        )
        failures.extend(f"caption_seo: {failure}" for failure in seo_report["failures"])

    return {
        "ok": not failures,
        "failures": failures,
        "source_evidence_state": evidence_report["state"],
        "fact_accuracy_verified": False,
    }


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
    voice_identity_path = ROOT / "config" / "ch3-voice-identity.json"
    try:
        voice_identity = json.loads(voice_identity_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        voice_identity = None
    report = evaluate_asset(asset, voice_identity)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
