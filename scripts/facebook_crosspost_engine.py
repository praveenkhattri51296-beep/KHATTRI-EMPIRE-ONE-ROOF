#!/usr/bin/env python3
"""Find CH2 assets that Facebook may safely remix after independent release.

A Facebook draft cannot grant itself rights. Eligibility requires all of:
(1) Facebook's configured source allowlist is exactly CH2;
(2) CH2's actual review checks are all exactly ``pass``;
(3) a CH2-authored source-release receipt binds the video/caption paths and
    hashes to that exact review-status file; and
(4) the independent exact-asset rights-clearance gate reports VERIFIED.

CH3 and Instagram are never scanned as Facebook sources. This module is
read-only and performs no network call or posting.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CH2_EP_REL = Path("toonbaazi/production/episodes/tb-s01e01")
CH2_REVIEW_STATUS_REL = CH2_EP_REL / "review-status.json"
CH2_SOURCE_RELEASE_REL = CH2_EP_REL / "facebook-source-release.json"
FACEBOOK_STRATEGY_REL = Path("config/facebook-content-strategy.json")
SOURCE_RELEASE_CONTRACT_REL = Path("config/facebook-source-release-contract.json")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
REQUIRED_REVIEW_CHECKS = frozenset({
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
})
REQUIRED_RECEIPT_FIELDS = frozenset({
    "episode", "release_state", "source_video_path", "source_video_sha256",
    "captions_srt_path", "captions_srt_sha256", "review_status_sha256",
    "facebook_post_text", "draft_placeholder",
})
sys.path.insert(0, str(ROOT))
from scripts import rights_clearance_gate  # noqa: E402


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def _sha256(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _safe_file(root: Path, rel: Any) -> Path | None:
    if not isinstance(rel, str) or not rel.strip():
        return None
    pure = PurePosixPath(rel)
    if pure.is_absolute() or ".." in pure.parts or "\\" in rel:
        return None
    candidate = root / Path(*pure.parts)
    try:
        resolved_root = root.resolve()
        cursor = root
        for part in pure.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                return None
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(resolved_root) or not resolved.is_file():
            return None
        return resolved
    except (OSError, RuntimeError):
        return None


def _release_contract(root: Path) -> dict[str, Any] | None:
    contract_path = _safe_file(root, SOURCE_RELEASE_CONTRACT_REL.as_posix())
    contract = _load_json(contract_path) if contract_path is not None else None
    if contract is None:
        return None
    review_checks = contract.get("required_review_checks")
    receipt_fields = contract.get("required_fields")
    acceptance = contract.get("acceptance")
    if (
        contract.get("schema") != "CH2_FACEBOOK_SOURCE_RELEASE_CONTRACT_V1"
        or contract.get("source_channel") != "CH2"
        or contract.get("receipt_path") != CH2_SOURCE_RELEASE_REL.as_posix()
        or contract.get("required_receipt_schema") != "CH2_FACEBOOK_SOURCE_RELEASE_V1"
        or not isinstance(review_checks, list)
        or any(not isinstance(name, str) or not name for name in review_checks)
        or len(review_checks) != len(set(review_checks))
        or set(review_checks) != REQUIRED_REVIEW_CHECKS
        or not isinstance(receipt_fields, list)
        or any(not isinstance(name, str) or not name for name in receipt_fields)
        or len(receipt_fields) != len(set(receipt_fields))
        or set(receipt_fields) != REQUIRED_RECEIPT_FIELDS
        or not isinstance(acceptance, dict)
        or acceptance.get("release_state") != "READY"
        or acceptance.get("review_checks") != "every value must be exactly pass"
        or acceptance.get("rights_gate_state") != "VERIFIED"
        or acceptance.get("paths_must_resolve_inside_repository") is not True
        or acceptance.get("file_hashes_must_be_recomputed") is not True
        or acceptance.get("facebook_post_text_must_be_nonempty_and_nonplaceholder") is not True
    ):
        return None
    return contract


def _verified_source(root: Path) -> dict[str, Any] | None:
    root = Path(root).resolve()
    strategy_path = _safe_file(root, FACEBOOK_STRATEGY_REL.as_posix())
    strategy = _load_json(strategy_path) if strategy_path is not None else None
    contract = _release_contract(root)
    if strategy is None or strategy.get("source_channels") != ["CH2"] or contract is None:
        return None

    review_path = _safe_file(root, CH2_REVIEW_STATUS_REL.as_posix())
    review = _load_json(review_path) if review_path is not None else None
    checks = review.get("checks") if isinstance(review, dict) else None
    if (
        not isinstance(checks, dict)
        or set(checks) != REQUIRED_REVIEW_CHECKS
        or any(value != "pass" for value in checks.values())
        or review.get("episode") != CH2_EP_REL.name
    ):
        return None

    release_path = _safe_file(root, CH2_SOURCE_RELEASE_REL.as_posix())
    release = _load_json(release_path) if release_path is not None else None
    if not isinstance(release, dict) or not REQUIRED_RECEIPT_FIELDS.issubset(release):
        return None
    if (
        release.get("schema") != "CH2_FACEBOOK_SOURCE_RELEASE_V1"
        or release.get("source_channel") != "CH2"
        or release.get("episode") != CH2_EP_REL.name
        or release.get("episode") != review.get("episode")
        or release.get("release_state") != "READY"
        or release.get("review_status_sha256") != _sha256(review_path)
    ):
        return None

    video_path = _safe_file(root, release.get("source_video_path"))
    captions_path = _safe_file(root, release.get("captions_srt_path"))
    episode_root = (root / CH2_EP_REL).resolve()
    if (
        video_path is None or captions_path is None
        or not video_path.is_relative_to(episode_root)
        or not captions_path.is_relative_to(episode_root)
    ):
        return None
    video_sha = release.get("source_video_sha256")
    captions_sha = release.get("captions_srt_sha256")
    if (
        video_path is None or captions_path is None
        or not isinstance(video_sha, str) or not SHA256_RE.fullmatch(video_sha)
        or not isinstance(captions_sha, str) or not SHA256_RE.fullmatch(captions_sha)
        or _sha256(video_path) != video_sha
        or _sha256(captions_path) != captions_sha
    ):
        return None

    rights_report, _ = rights_clearance_gate.evaluate(root)
    if rights_report.get("state") != "VERIFIED" or rights_report.get("full_rights_cleared") is not True:
        return None

    post_text = release.get("facebook_post_text")
    if not isinstance(post_text, str) or not post_text.strip() or release.get("draft_placeholder") is not False:
        return None

    return {
        "source_channel": "CH2",
        "episode": release["episode"],
        "source_video_path": str(video_path.relative_to(root.resolve())).replace("\\", "/"),
        "source_video_sha256": video_sha,
        "captions_srt_path": str(captions_path.relative_to(root.resolve())).replace("\\", "/"),
        "captions_srt_sha256": captions_sha,
        "source_release_path": str(release_path.relative_to(root)).replace("\\", "/"),
        "review_status_sha256": release["review_status_sha256"],
        "rights_cleared": True,
        "source_qc_state": "pass",
        "facebook_post_text": post_text.strip(),
    }


def eligible_source_assets(root: Path = ROOT) -> list[dict[str, Any]]:
    """Return only exact CH2 releases whose review, hashes and rights gate pass."""
    source = _verified_source(root)
    return [source] if source is not None else []


def build_manifest(root: Path = ROOT) -> dict[str, Any]:
    eligible = eligible_source_assets(root)
    return {
        "schema": "FACEBOOK_CROSSPOST_ELIGIBILITY_V2",
        "eligible_count": len(eligible),
        "eligible": eligible,
        "truth": (
            "Eligibility requires a CH2-only allowlist, exact-pass CH2 review, a "
            "hash-bound CH2 source-release receipt and the independent exact-asset "
            "rights gate in VERIFIED state. Facebook-side claims alone never clear a source."
        ),
        "external_network_calls": 0,
        "publishing_performed": False,
    }


def main() -> int:
    report = build_manifest(ROOT)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
