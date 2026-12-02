#!/usr/bin/env python3
"""Read-only operations gate for the non-CH1 channel kits.

This gate checks the kit contracts, identity boundaries, security gates and
real local production prerequisites for CH2, Facebook, CH3 and Instagram.
It deliberately does NOT edit CH1, inspect credentials, call platform APIs,
post content, or claim that a configured schedule proves a live 24/7 runtime.

Exit status is 0 when the contracts are structurally valid, even if a channel
is operationally BLOCKED. That distinction lets a scheduled monitor report
real owner/runtime blockers without treating a safe hold as a code failure.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.facebook_crosspost_engine import eligible_source_assets as _eligible_facebook_sources  # noqa: E402
from scripts.ch3_quality_gate import evaluate_asset as _evaluate_ch3_asset  # noqa: E402

REGISTRY_REL = Path("config/channel-kit-registry.json")
EXPECTED_CHANNELS = ("CH2", "Facebook", "CH3", "Instagram")
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{1,79}$")


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _safe_repo_path(value: Any) -> Path | None:
    if not isinstance(value, str) or not value.strip():
        return None
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts or "\\" in value:
        return None
    return Path(*pure.parts)


def _exists(root: Path, value: Any) -> bool:
    rel = _safe_repo_path(value)
    if rel is None:
        return False
    candidate = root / rel
    try:
        cursor = root
        for part in rel.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                return False
        resolved_root = root.resolve()
        resolved = candidate.resolve(strict=True)
        return resolved.is_relative_to(resolved_root) and resolved.is_file()
    except (OSError, RuntimeError):
        return False


def _source_review(root: Path) -> tuple[bool, list[str]]:
    """Require every CH2 review check to be exactly 'pass'; pending-pass
    variants and Facebook-side self-claims do not count as source clearance.
    The full exact-asset rights gate is separately listed as a hard gate in
    the CH2 kit and is still required for actual reuse/publishing.
    """
    contract_rel = "config/facebook-source-release-contract.json"
    if not _exists(root, contract_rel):
        return False, ["Facebook source-release contract is missing or unsafe"]
    contract = _read_json(root / contract_rel)
    required = contract.get("required_review_checks") if isinstance(contract, dict) else None
    if (
        not isinstance(required, list)
        or not required
        or any(not isinstance(name, str) or not name for name in required)
        or len(required) != len(set(required))
    ):
        return False, ["Facebook source-release contract has no valid required_review_checks list"]
    review_rel = "toonbaazi/production/episodes/tb-s01e01/review-status.json"
    if not _exists(root, review_rel):
        return False, ["CH2 review-status checks are missing or unreadable"]
    path = root / review_rel
    status = _read_json(path)
    checks = status.get("checks") if isinstance(status, dict) else None
    if not isinstance(checks, dict) or not checks:
        return False, ["CH2 review-status checks are missing or unreadable"]
    if set(checks) != set(required):
        missing = sorted(set(required) - set(checks))
        unexpected = sorted(set(checks) - set(required))
        detail = []
        if missing:
            detail.append("missing=" + ",".join(missing))
        if unexpected:
            detail.append("unexpected=" + ",".join(unexpected))
        return False, ["CH2 review-status check set does not match the release contract (" + "; ".join(detail) + ")"]
    pending = [str(name) for name, value in checks.items() if value != "pass"]
    if pending:
        return False, ["CH2 review checks are not all exact 'pass': " + ", ".join(sorted(pending))]
    return True, []


def _media_exists_from_manifest(root: Path, manifest_rel: str) -> bool:
    manifest_path = _safe_repo_path(manifest_rel)
    if manifest_path is None or not _exists(root, manifest_rel):
        return False
    manifest = _read_json(root / manifest_path)
    rel = manifest.get("video_path") if isinstance(manifest, dict) else None
    video_path = _safe_repo_path(rel)
    if video_path is None:
        return False
    manifest_text = manifest_path.as_posix()
    if manifest_text.startswith("ch3/"):
        expected_prefix = PurePosixPath("ch3/production/rendered")
    elif manifest_text.startswith("instagram/"):
        expected_prefix = PurePosixPath("instagram/production/rendered")
    else:
        return False
    if not video_path.is_relative_to(Path(*expected_prefix.parts)) or not _exists(root, rel):
        return False
    try:
        return (root / video_path).stat().st_size > 0
    except OSError:
        return False


def _check_team_and_contract(root: Path, manifest: dict[str, Any], expected_id: str) -> tuple[list[str], list[str]]:
    issues: list[str] = []
    implementation_gaps: list[str] = []
    if manifest.get("schema") != "CHANNEL_PRODUCTION_KIT_V1":
        issues.append("kit schema is not CHANNEL_PRODUCTION_KIT_V1")
    if manifest.get("channel_id") != expected_id:
        issues.append(f"kit channel_id must be {expected_id}")

    team = manifest.get("production_team")
    if not isinstance(team, list) or not team:
        issues.append("production_team is missing or empty")
    else:
        seen_roles: set[str] = set()
        for row in team:
            if not isinstance(row, dict):
                issues.append("production_team contains a non-object role")
                continue
            role = row.get("role")
            if not isinstance(role, str) or not role.strip() or role in seen_roles:
                issues.append("production_team has a missing or duplicate role name")
            else:
                seen_roles.add(role)
            entrypoint = row.get("entrypoint")
            if entrypoint is None:
                implementation_gaps.append(f"production role {role or '<unnamed>'} has no implemented entrypoint")
            elif not _exists(root, entrypoint):
                implementation_gaps.append(f"production role {role or '<unnamed>'} entrypoint is missing or unsafe")

    gates = manifest.get("security_gates")
    if not isinstance(gates, list) or not gates:
        issues.append("security_gates is missing or empty")
    else:
        for gate in gates:
            if not _exists(root, gate):
                issues.append(f"security gate is missing or unsafe: {gate}")

    publishing = manifest.get("publishing")
    if not isinstance(publishing, dict) or publishing.get("default_enabled") is not False:
        issues.append("external publishing must be explicitly disabled by default")
    env_names = publishing.get("required_environment_names", []) if isinstance(publishing, dict) else []
    if not isinstance(env_names, list) or any(
        not isinstance(name, str) or not ENV_NAME.fullmatch(name) for name in env_names
    ):
        issues.append("required_environment_names must contain variable names only, never secret values")

    scheduler = manifest.get("scheduler")
    if not isinstance(scheduler, dict):
        issues.append("scheduler contract is missing")
    else:
        workflow = scheduler.get("workflow")
        if not _exists(root, workflow):
            issues.append(f"scheduled workflow is missing or unsafe: {workflow}")
        else:
            workflow_text = (root / _safe_repo_path(workflow)).read_text(encoding="utf-8")  # type: ignore[arg-type]
            if "schedule:" not in workflow_text or "permissions:" not in workflow_text:
                issues.append("scheduled workflow must declare a schedule and explicit permissions")
            if "persist-credentials: false" not in workflow_text:
                issues.append("scheduled workflow must disable checkout credential persistence")

    security = manifest.get("source_policy")
    if not isinstance(security, dict) or not isinstance(security.get("allowed_channels"), list):
        issues.append("source_policy.allowed_channels is missing")

    return issues, implementation_gaps


def _operational_blockers(root: Path, channel_id: str, manifest: dict[str, Any]) -> list[str]:
    blockers: list[str] = []
    publishing = manifest.get("publishing")
    if not isinstance(publishing, dict):
        publishing = {}
    if channel_id == "CH2":
        lock = _read_json(root / "config/toonbaazi-channel-lock.json") or {}
        grant = _read_json(root / "toonbaazi/production/owner-autonomy-grant.json") or {}
        review_ok, review_failures = _source_review(root)
        if lock.get("external_publish_authorized") is not True:
            blockers.append("CH2 external publishing is still owner-locked")
        checkpoints = grant.get("owner_retained_checkpoints")
        if not isinstance(checkpoints, list):
            blockers.append("CH2 owner-retained checkpoint record is missing")
        else:
            open_checkpoints = [
                str(row.get("checkpoint"))
                for row in checkpoints
                if isinstance(row, dict)
                and (str(row.get("status", "")).upper().startswith(("NOT STARTED", "OPEN", "PENDING")))
            ]
            if open_checkpoints:
                blockers.append("CH2 owner checkpoints remain open: " + ", ".join(open_checkpoints))
        if not review_ok:
            blockers.extend(review_failures)
        ch2_video = root / "runtime/ch2-autopilot/inbox/tb-s01e01.mp4"
        if not ch2_video.is_file() or ch2_video.stat().st_size <= 0:
            blockers.append("CH2 final rendered episode video is not present in the workflow's expected inbox")
        if not (root / "state/ch2-clip-approvals.json").is_file():
            blockers.append("CH2 one-time sample-clip approval receipt is not present")

    elif channel_id == "Facebook":
        strategy = _read_json(root / "config/facebook-content-strategy.json") or {}
        if strategy.get("source_channels") != ["CH2"]:
            blockers.append("Facebook source allowlist must remain exactly CH2")
        native = strategy.get("native_presentation")
        required_edits = {"vertical_safe_reframe", "burned_in_native_captions", "facebook_branding_overlay"}
        if not isinstance(native, dict) or native.get("profile_id") != "FACEBOOK_NATIVE_CUT_V1":
            blockers.append("Facebook-native edit profile is missing")
        else:
            native_edits = native.get("required_edits")
            if (
                native.get("must_differ_visibly_from_source") is not True
                or native.get("exact_source_copy_allowed") is not False
                or not isinstance(native_edits, list)
                or any(not isinstance(edit, str) for edit in native_edits)
                or not required_edits.issubset(set(native_edits))
            ):
                blockers.append("Facebook distinct-presentation policy is incomplete")
        source_ok, source_failures = _source_review(root)
        if not source_ok:
            blockers.extend("Facebook blocked upstream: " + failure for failure in source_failures)
        source_release_path = root / "toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json"
        if not source_release_path.is_file():
            blockers.append("CH2 hash-bound Facebook source-release receipt is not present")
        elif not _eligible_facebook_sources(root):
            blockers.append("CH2 source-release receipt, complete review checks or exact-asset rights gate is not verified")
        if not _exists(root, "scripts/facebook_asset_render_engine.py"):
            blockers.append("Facebook native video renderer is not implemented")
        if not _exists(root, "scripts/facebook_posting_automation.py"):
            blockers.append("Facebook local posting gate/queue is not implemented")
        if publishing.get("publisher") is None:
            blockers.append("Facebook Graph API publisher and owner-approved Page binding are not implemented")

    elif channel_id == "CH3":
        direction = _read_json(root / "config/ch3-content-direction.json") or {}
        if direction.get("persona_type") != "disclosed_ai_standalone_research_desk" or direction.get("disclosed_as_ai") is not True:
            blockers.append("CH3 standalone disclosed-AI identity contract is not valid")
        signals = _read_json(root / "config/ch3-trend-signals.json") or {}
        rows = signals.get("signals")
        if not isinstance(rows, list) or not rows:
            blockers.append("CH3 live, source-attributed trend feed is empty or missing")
        draft = _read_json(root / "ch3/production/drafts/CH3-DRAFT-001.json") or {}
        if draft.get("draft_placeholder") is True:
            blockers.append("CH3 current draft is a structural placeholder, not production-ready content")
        voice_identity = _read_json(root / "config/ch3-voice-identity.json")
        quality = _evaluate_ch3_asset(draft, voice_identity=voice_identity, root=root)
        if not quality.get("ok"):
            details = "; ".join(str(item) for item in quality.get("failures", [])[:6])
            blockers.append("CH3 own source/rights/disclosure/quality gate rejects the current draft" + (f": {details}" if details else ""))
        if not _exists(root, "scripts/ch3_fact_check_gate.py"):
            blockers.append("CH3 hash-bound citation-coverage preflight is not implemented")
        blockers.append("CH3 citation coverage is not fact verification; independent fact-check approval is unavailable")
        if not _media_exists_from_manifest(root, "ch3/production/first-asset-manifest.json"):
            blockers.append("CH3 rendered video referenced by its manifest is absent from this runtime")
        if publishing.get("publisher") is None:
            blockers.append("CH3 channel-scoped YouTube publisher and channel-ID binding are not implemented")

    elif channel_id == "Instagram":
        persona = _read_json(root / "config/instagram-persona-strategy.json") or {}
        ch3 = _read_json(root / "config/ch3-content-direction.json") or {}
        if persona.get("disclosed_as_ai") is not True or persona.get("persona_type") == ch3.get("persona_type"):
            blockers.append("Instagram identity is missing or not distinct from CH3")
        draft = _read_json(root / "instagram/production/drafts/IG-DRAFT-001.json") or {}
        if draft.get("draft_placeholder") is True:
            blockers.append("Instagram current draft is a structural placeholder, not production-ready content")
        if not _media_exists_from_manifest(root, "instagram/production/first-post-manifest.json"):
            blockers.append("Instagram rendered video referenced by its manifest is absent from this runtime")
        if not _exists(root, "instagram/production/rights-ledger.json"):
            blockers.append("Instagram's own exact-asset rights ledger is not implemented")
        if publishing.get("publisher") is None:
            blockers.append("Instagram Graph API publisher and account binding are not implemented")

    # A config file or a scheduled GitHub job is not proof of an installed,
    # healthy always-on host. No independent runtime probe exists yet.
    blockers.append("24/7 runtime is not independently attested by a live host heartbeat")
    return blockers


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    registry_path = root / REGISTRY_REL
    registry = _read_json(registry_path)
    if not isinstance(registry, dict):
        return {
            "schema": "NON_CH1_CHANNEL_OPERATIONS_GATE_V1",
            "ok": False,
            "state": "INVALID_REGISTRY",
            "failures": ["channel-kit registry is missing or invalid JSON"],
            "channels": [],
            "truth": "No channel readiness is inferred from a missing registry.",
        }

    managed = registry.get("managed_channels")
    kit_paths = registry.get("kits")
    excluded = registry.get("excluded_channels")
    contract_failures: list[str] = []
    if managed != list(EXPECTED_CHANNELS):
        contract_failures.append("managed_channels must be exactly CH2, Facebook, CH3, Instagram in canonical order")
    if not isinstance(excluded, dict) or "CH1" not in excluded:
        contract_failures.append("CH1 must be explicitly excluded from this non-CH1 kit set")
    if not isinstance(kit_paths, dict) or set(kit_paths) != set(EXPECTED_CHANNELS):
        contract_failures.append("kit registry must define exactly one kit for each managed channel")
        kit_paths = {}

    rows: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for channel_id in EXPECTED_CHANNELS:
        raw_path = kit_paths.get(channel_id) if isinstance(kit_paths, dict) else None
        rel_path = _safe_repo_path(raw_path)
        if rel_path is None:
            rows.append({"channel": channel_id, "state": "INVALID_KIT_PATH", "kit_issues": ["kit path is missing or unsafe"], "operational_blockers": []})
            contract_failures.append(f"{channel_id} kit path is missing or unsafe")
            continue
        rel_text = rel_path.as_posix()
        if rel_text in seen_paths:
            contract_failures.append(f"duplicate kit path: {rel_text}")
        seen_paths.add(rel_text)
        manifest = _read_json(root / rel_path)
        if manifest is None:
            rows.append({"channel": channel_id, "state": "MISSING_KIT", "kit_issues": ["kit manifest missing or invalid JSON"], "operational_blockers": []})
            contract_failures.append(f"{channel_id} kit manifest is missing or invalid")
            continue
        kit_issues, implementation_gaps = _check_team_and_contract(root, manifest, channel_id)
        identity = manifest.get("identity")
        if not isinstance(identity, dict) or not _exists(root, identity.get("contract")):
            kit_issues.append("identity contract is missing or unsafe")
        else:
            identity_key = identity.get("key")
            identity_doc = _read_json(root / _safe_repo_path(identity.get("contract")))  # type: ignore[arg-type]
            if (
                not isinstance(identity_key, str)
                or not identity_key
                or identity_doc is None
                or identity_doc.get(identity_key) != identity.get("value")
            ):
                kit_issues.append("kit identity does not match its authoritative channel contract")
        if channel_id == "CH3":
            ch3_identity = _read_json(root / "config/ch3-content-direction.json") or {}
            if ch3_identity.get("disclosed_as_ai") is not True or ch3_identity.get("persona_type") != "disclosed_ai_standalone_research_desk":
                kit_issues.append("CH3 must remain its own disclosed-AI research-desk identity")
        if channel_id == "Instagram":
            ig_identity = _read_json(root / "config/instagram-persona-strategy.json") or {}
            ch3_identity = _read_json(root / "config/ch3-content-direction.json") or {}
            if ig_identity.get("disclosed_as_ai") is not True or ig_identity.get("persona_type") == ch3_identity.get("persona_type"):
                kit_issues.append("Instagram identity must stay disclosed and distinct from CH3")
        source_policy = manifest.get("source_policy")
        expected_sources = {"CH2": ["CH2"], "Facebook": ["CH2"], "CH3": ["CH3"], "Instagram": []}[channel_id]
        if not isinstance(source_policy, dict) or source_policy.get("allowed_channels") != expected_sources:
            kit_issues.append(f"source allowlist must be exactly {expected_sources}")
        contract_failures.extend(f"{channel_id}: {issue}" for issue in kit_issues)
        operational = _operational_blockers(root, channel_id, manifest)
        rows.append({
            "channel": channel_id,
            "kit_path": rel_text,
            "state": "KIT_CONTRACT_INVALID" if kit_issues else (
                "BLOCKED_OPERATIONAL" if operational or implementation_gaps else "READY"
            ),
            "kit_issues": kit_issues,
            "implementation_gaps": implementation_gaps,
            "operational_blockers": operational,
        })

    return {
        "schema": "NON_CH1_CHANNEL_OPERATIONS_GATE_V1",
        "ok": not contract_failures,
        "state": "CONTRACT_INVALID" if contract_failures else (
            "READY" if rows and all(row.get("state") == "READY" for row in rows) else "BLOCKED_OPERATIONAL"
        ),
        "managed_channels": list(EXPECTED_CHANNELS),
        "excluded_channels": ["CH1"],
        "contracts_valid": not contract_failures,
        "contract_failures": contract_failures,
        "operationally_ready_channels": [row["channel"] for row in rows if row.get("state") == "READY"],
        "channels": rows,
        "external_network_calls": 0,
        "owner_credentials_read": False,
        "publishing_performed": False,
        "truth": registry.get(
            "runtime_truth",
            "A configured kit, source file, manifest or GitHub schedule does not prove a live 24/7 runtime or authorize publishing.",
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=EXPECTED_CHANNELS, help="Report one kit; default reports all four.")
    args = parser.parse_args(argv)
    report = evaluate(ROOT)
    if args.channel:
        report["channels"] = [row for row in report["channels"] if row.get("channel") == args.channel]
        report["managed_channels"] = [args.channel]
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report.get("contracts_valid") else 2


if __name__ == "__main__":
    raise SystemExit(main())
