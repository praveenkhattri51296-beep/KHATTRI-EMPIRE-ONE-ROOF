#!/usr/bin/env python3
"""Read-only operations gate for the non-CH1 channel kits.

This gate checks the kit contracts, identity boundaries, security gates and
real local production prerequisites for CH2, Facebook, CH3 and Instagram. JSON
inputs are read only from regular repo-local files; symlinked inputs fail
closed. It deliberately does NOT edit CH1, inspect credentials, call platform
APIs, post content, or claim that a configured schedule proves a live 24/7 runtime.

Exit status is 0 when the contracts are structurally valid, even if a channel
is operationally BLOCKED. That distinction lets a scheduled monitor report
real owner/runtime blockers without treating a safe hold as a code failure.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.ch3_quality_gate import evaluate_asset as _evaluate_ch3_asset  # noqa: E402

REGISTRY_REL = Path("config/channel-kit-registry.json")
EXPECTED_CHANNELS = ("CH2", "Facebook", "CH3", "Instagram")
CAPTION_SEO_FRAMEWORK = "scripts/viral_caption_seo_framework.py"
CAPTION_SEO_POLICY = "config/viral-caption-seo-policy.json"
CAPTION_SEO_PROFILES = {
    "CH2": "config/ch2-caption-seo-profile.json",
    "Facebook": "config/facebook-caption-seo-profile.json",
    "CH3": "config/ch3-caption-seo-profile.json",
    "Instagram": "config/instagram-caption-seo-profile.json",
}
PROFILE_PICTURE_PATHS = {
    "CH3": "channel-kits/ch3/branding/profile-picture.png",
    "Instagram": "channel-kits/instagram/branding/profile-picture.png",
}
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{1,79}$")
FACEBOOK_SOURCE_RELEASE_REL = "config/facebook-source-release-contract.json"
FACEBOOK_RECEIPT_REL = "toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json"
FACEBOOK_REVIEW_CHECKS = [
    "authoritative_long_form_foundation",
    "runtime_300_600",
    "required_story_beats",
    "khattri_consequential_not_compulsory_winner",
    "golu_agency_and_payoff",
    "rocky_competence_not_permanent_fool",
    "original_plot_dialogue_and_composition_declaration",
    "dangerous_cyber_instruction_absent",
    "dark_comedy_target_review",
    "title_thumbnail_promise_match",
    "voice_consent_and_table_read",
    "animatic_retention",
    "asset_rights",
    "render_technical_qc",
    "owner_story_approval",
]
FACEBOOK_RECEIPT_FIELDS = [
    "episode", "source_channel", "release_state", "source_video_path",
    "source_video_sha256", "captions_srt_path", "captions_srt_sha256",
    "review_status_sha256", "rights_gate_state", "facebook_post_text", "draft_placeholder",
]
FACEBOOK_OWNERSHIP_BOUNDARY = {
    "source_asset_owner": "CH2",
    "source_release_receipt_writer": "CH2_RELEASE_PIPELINE_ONLY",
    "facebook_native_output_owner": "FACEBOOK",
    "facebook_production_team_and_toolchain_separate_from_ch2": True,
    "facebook_may_consume_only_hash_bound_released_ch2_assets": True,
    "facebook_may_write_or_upgrade_ch2_source_release": False,
    "facebook_may_change_ch2_review_or_rights_state": False,
    "credentials_shared_between_teams": False,
    "work_queues_shared_between_teams": False,
    "source_release_grants_facebook_publish_authority": False,
}
FACEBOOK_RELEASE_ACCEPTANCE = {
    "source_channel": "CH2",
    "release_state": "READY",
    "review_checks": "every value must be exactly pass and release_ready must be true",
    "rights_gate_state": "VERIFIED",
    "paths_must_resolve_inside_repository": True,
    "file_hashes_must_be_recomputed": True,
    "facebook_post_text_must_be_nonempty_and_nonplaceholder": True,
    "draft_placeholder": False,
}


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


def _safe_file_path(root: Path, value: Any) -> Path | None:
    """Resolve a regular repo file without traversing any symlink component."""
    rel = _safe_repo_path(value.as_posix() if isinstance(value, Path) else value)
    if rel is None:
        return None
    candidate = root / rel
    try:
        cursor = root
        for part in rel.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                return None
        resolved_root = root.resolve(strict=True)
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(resolved_root) or not resolved.is_file():
            return None
        return resolved
    except (OSError, RuntimeError):
        return None


def _read_repo_json(root: Path, value: Any) -> dict[str, Any] | None:
    """Read JSON only after enforcing the repo-local, no-symlink boundary."""
    safe_path = _safe_file_path(root, value)
    return _read_json(safe_path) if safe_path is not None else None


def _exists(root: Path, value: Any) -> bool:
    return _safe_file_path(root, value) is not None


def _facebook_source_contract(root: Path) -> tuple[dict[str, Any] | None, list[str]]:
    contract = _read_repo_json(root, FACEBOOK_SOURCE_RELEASE_REL)
    if contract is None:
        return None, ["Facebook source-release contract is missing or invalid"]
    failures: list[str] = []
    if (
        contract.get("schema") != "CH2_FACEBOOK_SOURCE_RELEASE_CONTRACT_V1"
        or contract.get("version") != 1
        or contract.get("receipt_path") != FACEBOOK_RECEIPT_REL
        or contract.get("source_channel") != "CH2"
        or contract.get("required_receipt_schema") != "CH2_FACEBOOK_SOURCE_RELEASE_V1"
    ):
        failures.append("Facebook source-release contract identity or CH2 scope is invalid")
    if contract.get("required_review_checks") != FACEBOOK_REVIEW_CHECKS:
        failures.append("Facebook source-release contract review set is not the exact CH2 release set")
    if contract.get("required_fields") != FACEBOOK_RECEIPT_FIELDS:
        failures.append("Facebook source-release contract receipt fields are incomplete or changed")
    if contract.get("ownership_boundary") != FACEBOOK_OWNERSHIP_BOUNDARY:
        failures.append("Facebook source-release contract must preserve separate team/tool/queue ownership")
    if contract.get("acceptance") != FACEBOOK_RELEASE_ACCEPTANCE:
        failures.append("Facebook source-release acceptance rules are incomplete or changed")
    return (contract if not failures else None), failures


def _source_review(root: Path, *, facebook_consumer: bool = False) -> tuple[bool, list[str]]:
    """Require the fixed CH2 review set to be exactly 'pass'.

    Facebook additionally validates the source-release contract's ownership
    boundary; CH2's own review status is not blocked by Facebook team metadata.
    The exact-asset CH2 rights gate remains a separate prerequisite for reuse.
    """
    if facebook_consumer:
        contract, failures = _facebook_source_contract(root)
        if failures:
            return False, failures
    else:
        contract_rel = FACEBOOK_SOURCE_RELEASE_REL
        if not _exists(root, contract_rel):
            return False, ["Facebook source-release contract is missing or unsafe"]
        contract = _read_repo_json(root, contract_rel)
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
    status = _read_repo_json(root, review_rel)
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
    manifest = _read_repo_json(root, manifest_path)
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
    safe_video = _safe_file_path(root, video_path)
    if not video_path.is_relative_to(Path(*expected_prefix.parts)) or safe_video is None:
        return False
    try:
        return safe_video.stat().st_size > 0
    except OSError:
        return False


def _caption_seo_contract(
    root: Path,
    manifest: dict[str, Any],
    channel_id: str,
) -> tuple[list[str], list[str]]:
    issues: list[str] = []
    implementation_gaps: list[str] = []
    binding = manifest.get("caption_seo")
    expected = {
        "framework": CAPTION_SEO_FRAMEWORK,
        "policy": CAPTION_SEO_POLICY,
        "profile": CAPTION_SEO_PROFILES[channel_id],
        "output_field": "caption_seo",
    }
    if not isinstance(binding, dict):
        return ["channel caption_seo framework binding is missing or invalid"], implementation_gaps
    for field, value in expected.items():
        if binding.get(field) != value:
            issues.append(f"caption_seo {field} must be bound to {value}")
    if binding.get("viral_outcome_guaranteed") is not False or binding.get("publishing_enabled") is not False:
        issues.append("caption_seo must disclaim virality and remain non-publishing")

    for rel in (expected["framework"], expected["policy"], expected["profile"]):
        safe = _safe_repo_path(rel)
        if safe is None:
            issues.append(f"caption_seo path is unsafe: {rel}")
        elif not _exists(root, safe):
            implementation_gaps.append(f"caption_seo component is not present: {rel}")

    policy = _read_repo_json(root, expected["policy"])
    if policy is not None:
        if (
            policy.get("schema") != "VIRAL_CAPTION_SEO_POLICY_V1"
            or policy.get("supported_channels") != list(EXPECTED_CHANNELS)
        ):
            issues.append("caption_seo policy must cover exactly the four managed non-CH1 kits")
        guardrails = policy.get("guardrails")
        if (
            not isinstance(guardrails, dict)
            or guardrails.get("viral_outcome_guaranteed") is not False
            or guardrails.get("external_network_calls") is not False
            or guardrails.get("publish_authorized") is not False
            or guardrails.get("cross_channel_source_reuse_allowed") is not False
        ):
            issues.append("caption_seo policy has missing or unsafe guardrails")
    else:
        implementation_gaps.append(f"caption_seo policy is unreadable: {expected['policy']}")

    profile = _read_repo_json(root, expected["profile"])
    if profile is not None:
        allowed_sources = {
            "CH2": ["CH2"],
            "Facebook": ["CH2"],
            "CH3": ["CH3"],
            "Instagram": [],
        }[channel_id]
        if (
            profile.get("schema") != "CHANNEL_CAPTION_SEO_PROFILE_V1"
            or profile.get("channel_id") != channel_id
            or profile.get("allowed_source_channels") != allowed_sources
        ):
            issues.append(f"{channel_id} caption_seo profile identity or source boundary is invalid")
    else:
        implementation_gaps.append(f"caption_seo profile is unreadable: {expected['profile']}")
    return issues, implementation_gaps


def _png_dimensions(path: Path) -> tuple[int, int] | None:
    try:
        with path.open("rb") as handle:
            header = handle.read(24)
    except OSError:
        return None
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", header[16:24])
    return (width, height) if width > 0 and height > 0 else None


def _branding_contract(
    root: Path,
    manifest: dict[str, Any],
    channel_id: str,
) -> tuple[list[str], list[str]]:
    if channel_id not in PROFILE_PICTURE_PATHS:
        return [], []
    issues: list[str] = []
    gaps: list[str] = []
    branding = manifest.get("branding")
    expected_path = PROFILE_PICTURE_PATHS[channel_id]
    if not isinstance(branding, dict):
        return [f"{channel_id} profile-picture branding binding is missing"], gaps
    if (
        branding.get("profile_picture") != expected_path
        or branding.get("format") != "PNG"
        or branding.get("dimensions") != [1024, 1024]
        or not isinstance(branding.get("crop_safe"), str)
        or "circular-crop-safe" not in branding.get("crop_safe", "")
    ):
        issues.append(f"{channel_id} profile-picture contract must use its square PNG and circular safe zone")
    safe = _safe_file_path(root, expected_path)
    if safe is None:
        if _safe_repo_path(expected_path) is None:
            issues.append(f"{channel_id} profile-picture path is unsafe")
        else:
            gaps.append(f"{channel_id} profile picture is not present: {expected_path}")
    elif _png_dimensions(safe) != (1024, 1024):
        issues.append(f"{channel_id} profile picture must be a valid 1024x1024 PNG")
    return issues, gaps


def _check_team_and_contract(root: Path, manifest: dict[str, Any], expected_id: str) -> tuple[list[str], list[str]]:
    issues: list[str] = []
    implementation_gaps: list[str] = []
    if manifest.get("schema") != "CHANNEL_PRODUCTION_KIT_V1":
        issues.append("kit schema is not CHANNEL_PRODUCTION_KIT_V1")
    if manifest.get("channel_id") != expected_id:
        issues.append(f"kit channel_id must be {expected_id}")

    seo_issues, seo_gaps = _caption_seo_contract(root, manifest, expected_id)
    issues.extend(seo_issues)
    implementation_gaps.extend(seo_gaps)
    branding_issues, branding_gaps = _branding_contract(root, manifest, expected_id)
    issues.extend(branding_issues)
    implementation_gaps.extend(branding_gaps)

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
            elif _safe_repo_path(entrypoint) is None:
                issues.append(f"production role {role or '<unnamed>'} entrypoint is unsafe")
            elif not _exists(root, entrypoint):
                implementation_gaps.append(f"production role {role or '<unnamed>'} entrypoint is not implemented")

    gates = manifest.get("security_gates")
    if not isinstance(gates, list) or not gates:
        issues.append("security_gates is missing or empty")
    else:
        for gate in gates:
            if _safe_repo_path(gate) is None:
                issues.append(f"security gate path is unsafe: {gate}")
            elif not _exists(root, gate):
                implementation_gaps.append(f"security gate is not implemented: {gate}")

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
        workflow_rel = _safe_repo_path(workflow)
        if workflow_rel is None:
            issues.append(f"scheduled workflow path is missing or unsafe: {workflow}")
        elif not _exists(root, workflow):
            implementation_gaps.append(f"scheduled workflow is not present: {workflow}")
        else:
            try:
                workflow_text = (root / workflow_rel).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                issues.append("scheduled workflow cannot be read safely")
            else:
                if "schedule:" not in workflow_text or "permissions:" not in workflow_text:
                    issues.append("scheduled workflow must declare a schedule and explicit permissions")
                if "persist-credentials: false" not in workflow_text:
                    issues.append("scheduled workflow must disable checkout credential persistence")

    security = manifest.get("source_policy")
    if not isinstance(security, dict) or not isinstance(security.get("allowed_channels"), list):
        issues.append("source_policy.allowed_channels is missing")
    if expected_id == "Facebook":
        identity = manifest.get("identity")
        identity_scope = identity.get("identity_scope") if isinstance(identity, dict) else None
        if not isinstance(identity_scope, str) or "own separate kit, tools and production team" not in identity_scope:
            issues.append("Facebook must retain its own separate kit, tools and production team")
        if (
            not isinstance(security, dict)
            or security.get("allowed_channels") != ["CH2"]
            or security.get("release_contract") != "config/facebook-source-release-contract.json"
            or security.get("require_ch2_review_checks_all_pass") is not True
            or security.get("require_source_release_hashes") is not True
        ):
            issues.append("Facebook source policy must remain CH2-only and require the exact release contract")
        _validated, release_contract_failures = _facebook_source_contract(root)
        issues.extend(release_contract_failures)

    return issues, implementation_gaps


def _operational_blockers(root: Path, channel_id: str, manifest: dict[str, Any]) -> list[str]:
    blockers: list[str] = []
    publishing = manifest.get("publishing")
    if not isinstance(publishing, dict):
        publishing = {}
    if channel_id == "CH2":
        lock = _read_repo_json(root, "config/toonbaazi-channel-lock.json") or {}
        grant = _read_repo_json(root, "toonbaazi/production/owner-autonomy-grant.json") or {}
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
        ch2_video = _safe_file_path(root, "runtime/ch2-autopilot/inbox/tb-s01e01.mp4")
        if ch2_video is None or ch2_video.stat().st_size <= 0:
            blockers.append("CH2 final rendered episode video is not present in the workflow's expected inbox")
        if not _exists(root, "state/ch2-clip-approvals.json"):
            blockers.append("CH2 one-time sample-clip approval receipt is not present")

    elif channel_id == "Facebook":
        strategy = _read_repo_json(root, "config/facebook-content-strategy.json") or {}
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
        source_ok, source_failures = _source_review(root, facebook_consumer=True)
        if not source_ok:
            blockers.extend("Facebook blocked upstream: " + failure for failure in source_failures)
        if not _exists(root, "toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json"):
            blockers.append("CH2 hash-bound Facebook source-release receipt is not present")
        else:
            # A receipt file alone is not proof. Import the dedicated verifier
            # only when present so this inventory can still run and report the
            # missing verifier as a channel-local blocker.
            try:
                from scripts.facebook_crosspost_engine import eligible_source_assets
            except ImportError:
                blockers.append("Facebook source-release verifier is not implemented; CH2 reuse remains blocked")
            else:
                try:
                    eligible_sources = eligible_source_assets(root)
                except Exception as exc:  # noqa: BLE001 - inventory reports a safe fixed failure class
                    blockers.append("Facebook source-release verifier failed: " + type(exc).__name__)
                else:
                    if not eligible_sources:
                        blockers.append("CH2 source-release receipt, complete review checks or exact-asset rights gate is not verified")
        if not _exists(root, "scripts/facebook_asset_render_engine.py"):
            blockers.append("Facebook native video renderer is not implemented")
        if not _exists(root, "scripts/facebook_posting_automation.py"):
            blockers.append("Facebook local posting gate/queue is not implemented")
        publisher_path = publishing.get("publisher")
        if (
            not isinstance(publisher_path, str)
            or _safe_repo_path(publisher_path) is None
            or not _exists(root, publisher_path)
        ):
            blockers.append("Facebook Graph API publisher entrypoint is not implemented")
        if publishing.get("owner_approved_page_binding") is not True:
            blockers.append("Facebook owner-approved Page binding is not enabled in the kit; credential values are intentionally not inspected")

    elif channel_id == "CH3":
        direction = _read_repo_json(root, "config/ch3-content-direction.json") or {}
        if direction.get("persona_type") != "disclosed_ai_standalone_research_desk" or direction.get("disclosed_as_ai") is not True:
            blockers.append("CH3 standalone disclosed-AI identity contract is not valid")
        signals = _read_repo_json(root, "config/ch3-trend-signals.json") or {}
        rows = signals.get("signals")
        if not isinstance(rows, list) or not rows:
            blockers.append("CH3 live, source-attributed trend feed is empty or missing")
        draft = _read_repo_json(root, "ch3/production/drafts/CH3-DRAFT-001.json") or {}
        if draft.get("draft_placeholder") is True:
            blockers.append("CH3 current draft is a structural placeholder, not production-ready content")
        voice_identity = _read_repo_json(root, "config/ch3-voice-identity.json")
        quality = _evaluate_ch3_asset(draft, voice_identity=voice_identity)
        if not quality.get("ok"):
            details = "; ".join(str(item) for item in quality.get("failures", [])[:6])
            blockers.append("CH3 own source/rights/disclosure/quality gate rejects the current draft" + (f": {details}" if details else ""))
        if not _exists(root, "scripts/ch3_fact_check_gate.py"):
            blockers.append("CH3 hash-bound citation-coverage preflight is not implemented")
        blockers.append("CH3 citation coverage is not fact verification; independent fact-check approval is unavailable")
        if not _media_exists_from_manifest(root, "ch3/production/first-asset-manifest.json"):
            blockers.append("CH3 rendered video referenced by its manifest is absent from this runtime")
        publisher_path = publishing.get("publisher")
        if (
            not isinstance(publisher_path, str)
            or _safe_repo_path(publisher_path) is None
            or not _exists(root, publisher_path)
        ):
            blockers.append("CH3 YouTube publisher entrypoint is not implemented")
        if publishing.get("owner_approved_channel_binding") is not True:
            blockers.append("CH3 owner-approved YouTube channel-ID binding is not enabled in the kit; credential values are intentionally not inspected")

    elif channel_id == "Instagram":
        persona = _read_repo_json(root, "config/instagram-persona-strategy.json") or {}
        ch3 = _read_repo_json(root, "config/ch3-content-direction.json") or {}
        if persona.get("disclosed_as_ai") is not True or persona.get("persona_type") == ch3.get("persona_type"):
            blockers.append("Instagram identity is missing or not distinct from CH3")
        draft = _read_repo_json(root, "instagram/production/drafts/IG-DRAFT-001.json") or {}
        if draft.get("draft_placeholder") is True:
            blockers.append("Instagram current draft is a structural placeholder, not production-ready content")
        if not _media_exists_from_manifest(root, "instagram/production/first-post-manifest.json"):
            blockers.append("Instagram rendered video referenced by its manifest is absent from this runtime")
        if not _exists(root, "instagram/production/rights-ledger.json"):
            blockers.append("Instagram's own exact-asset rights ledger is not implemented")
        publisher_path = publishing.get("publisher")
        if (
            not isinstance(publisher_path, str)
            or _safe_repo_path(publisher_path) is None
            or not _exists(root, publisher_path)
        ):
            blockers.append("Instagram Graph API publisher entrypoint is not implemented")
        if publishing.get("owner_approved_account_binding") is not True:
            blockers.append("Instagram owner-approved account binding is not enabled in the kit; credential values are intentionally not inspected")

    # A config file or a scheduled GitHub job is not proof of an installed,
    # healthy always-on host. No independent runtime probe exists yet.
    blockers.append("24/7 runtime is not independently attested by a live host heartbeat")
    return blockers


def evaluate(root: Path = ROOT, *, channel: str | None = None) -> dict[str, Any]:
    if channel is not None and channel not in EXPECTED_CHANNELS:
        raise ValueError("channel must be one of the fixed non-CH1 kit identifiers")
    registry = _read_repo_json(root, REGISTRY_REL)
    if not isinstance(registry, dict):
        return {
            "schema": "NON_CH1_CHANNEL_OPERATIONS_GATE_V1",
            "ok": False,
            "state": "INVALID_REGISTRY",
            "preparation_state": "CONTRACT_REVIEW_REQUIRED",
            "activation_state": "NOT_LIVE",
            "account_creation_blocks_local_build": False,
            "failures": ["channel-kit registry is missing or invalid JSON"],
            "channels": [],
            "truth": "No channel readiness is inferred from a missing registry. An absent social account does not prevent preparing its local kit."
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
        if channel is not None and channel_id != channel:
            continue
        raw_path = kit_paths.get(channel_id) if isinstance(kit_paths, dict) else None
        rel_path = _safe_repo_path(raw_path)
        if rel_path is None:
            rows.append({
                "channel": channel_id,
                "state": "INVALID_KIT_PATH",
                "preparation_state": "CONTRACT_REVIEW_REQUIRED",
                "activation_state": "NOT_LIVE",
                "kit_issues": ["kit path is missing or unsafe"],
                "implementation_gaps": [],
                "operational_blockers": [],
            })
            contract_failures.append(f"{channel_id} kit path is missing or unsafe")
            continue
        rel_text = rel_path.as_posix()
        if rel_text in seen_paths:
            contract_failures.append(f"duplicate kit path: {rel_text}")
        seen_paths.add(rel_text)
        manifest = _read_repo_json(root, rel_path)
        if manifest is None:
            rows.append({
                "channel": channel_id,
                "state": "MISSING_KIT",
                "preparation_state": "PREPARATION_IN_PROGRESS",
                "activation_state": "NOT_LIVE",
                "kit_issues": ["kit manifest missing or invalid JSON"],
                "implementation_gaps": ["channel kit manifest is not present"],
                "operational_blockers": [],
            })
            contract_failures.append(f"{channel_id} kit manifest is missing or invalid")
            continue
        kit_issues, implementation_gaps = _check_team_and_contract(root, manifest, channel_id)
        identity = manifest.get("identity")
        if not isinstance(identity, dict):
            kit_issues.append("identity contract declaration is missing or invalid")
        else:
            identity_rel = _safe_repo_path(identity.get("contract"))
            identity_key = identity.get("key")
            if identity_rel is None or not isinstance(identity_key, str) or not identity_key:
                kit_issues.append("identity contract path or key is invalid")
            elif not _exists(root, identity_rel.as_posix()):
                implementation_gaps.append("authoritative identity contract is not present: " + identity_rel.as_posix())
            else:
                identity_doc = _read_repo_json(root, identity_rel)
                if identity_doc is None:
                    kit_issues.append("authoritative identity contract is invalid JSON")
                elif identity_doc.get(identity_key) != identity.get("value"):
                    kit_issues.append("kit identity does not match its authoritative channel contract")
        if channel_id == "CH3":
            ch3_path = "config/ch3-content-direction.json"
            ch3_identity = _read_repo_json(root, ch3_path)
            if ch3_identity is None and not _exists(root, ch3_path):
                implementation_gaps.append("CH3 disclosed-AI identity contract is not present")
            elif ch3_identity is None or ch3_identity.get("disclosed_as_ai") is not True or ch3_identity.get("persona_type") != "disclosed_ai_standalone_research_desk":
                kit_issues.append("CH3 must remain its own disclosed-AI research-desk identity")
        if channel_id == "Instagram":
            ig_path = "config/instagram-persona-strategy.json"
            ch3_path = "config/ch3-content-direction.json"
            ig_identity = _read_repo_json(root, ig_path)
            ch3_identity = _read_repo_json(root, ch3_path)
            if ig_identity is None and not _exists(root, ig_path):
                implementation_gaps.append("Instagram identity contract is not present")
            elif ch3_identity is None and not _exists(root, ch3_path):
                implementation_gaps.append("CH3 identity contract needed for separation check is not present")
            elif (
                ig_identity is None
                or ch3_identity is None
                or ig_identity.get("disclosed_as_ai") is not True
                or ig_identity.get("persona_type") == ch3_identity.get("persona_type")
            ):
                kit_issues.append("Instagram identity must stay disclosed and distinct from CH3")
        source_policy = manifest.get("source_policy")
        expected_sources = {"CH2": ["CH2"], "Facebook": ["CH2"], "CH3": ["CH3"], "Instagram": []}[channel_id]
        if not isinstance(source_policy, dict) or source_policy.get("allowed_channels") != expected_sources:
            kit_issues.append(f"source allowlist must be exactly {expected_sources}")
        contract_failures.extend(f"{channel_id}: {issue}" for issue in kit_issues)
        operational = _operational_blockers(root, channel_id, manifest)
        preparation_state = (
            "PREPARED_FOR_PLATFORM_SETUP"
            if not kit_issues and not implementation_gaps
            else "PREPARATION_IN_PROGRESS"
        )
        activation_state = "NOT_LIVE" if operational or kit_issues or implementation_gaps else "CHECKS_PASS_NOT_LIVE"
        rows.append({
            "channel": channel_id,
            "kit_path": rel_text,
            "state": "KIT_CONTRACT_INVALID" if kit_issues else (
                "BLOCKED_OPERATIONAL" if operational or implementation_gaps else "READY"
            ),
            "preparation_state": preparation_state,
            "activation_state": activation_state,
            "kit_issues": kit_issues,
            "implementation_gaps": implementation_gaps,
            "operational_blockers": operational,
        })

    preparation_ready = [row["channel"] for row in rows if row.get("preparation_state") == "PREPARED_FOR_PLATFORM_SETUP"]
    preparation_state = (
        "CONTRACT_REVIEW_REQUIRED" if contract_failures else
        "PREPARED_FOR_PLATFORM_SETUP" if rows and len(preparation_ready) == len(rows) else
        "PREPARATION_IN_PROGRESS"
    )
    return {
        "schema": "NON_CH1_CHANNEL_OPERATIONS_GATE_V1",
        "ok": not contract_failures,
        "state": "CONTRACT_INVALID" if contract_failures else (
            "READY" if rows and all(row.get("state") == "READY" for row in rows) else "BLOCKED_OPERATIONAL"
        ),
        "preparation_state": preparation_state,
        "activation_state": "NOT_LIVE" if not all(row.get("state") == "READY" for row in rows) else "CHECKS_PASS_NOT_LIVE",
        "account_creation_blocks_local_build": False,
        "prepared_for_platform_setup_channels": preparation_ready,
        "preparation_in_progress_channels": [row["channel"] for row in rows if row.get("preparation_state") == "PREPARATION_IN_PROGRESS"],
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
            "A configured kit, source file, manifest or GitHub schedule does not prove a live 24/7 runtime or authorize publishing. An uncreated platform account does not prevent preparing its isolated local kit.",
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=EXPECTED_CHANNELS, help="Report one kit; default reports all four.")
    args = parser.parse_args(argv)
    report = evaluate(ROOT, channel=args.channel)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report.get("contracts_valid") else 2


if __name__ == "__main__":
    raise SystemExit(main())
