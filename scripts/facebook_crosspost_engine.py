#!/usr/bin/env python3
"""Read-only verifier for Facebook's separately released CH2 source assets.

Facebook owns a separate kit, production team and toolchain. This consumer
accepts only a hash-bound CH2 release receipt after the exact CH2 review set,
repository-local media hashes and existing CH2 rights gate all verify. It does
not write a receipt, modify CH2 review/rights state, call a platform, publish,
or grant publishing authority.
"""
from __future__ import annotations

import hashlib
import json
import re
import stat
import sys
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_REL = "config/facebook-source-release-contract.json"
RECEIPT_REL = "toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json"
REVIEW_REL = "toonbaazi/production/episodes/tb-s01e01/review-status.json"
EPISODE = "tb-s01e01"
MAX_JSON_BYTES = 2 * 1024 * 1024
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
PLACEHOLDER_COPY_RE = re.compile(
    r"^(?:\[?(?:placeholder|todo|tbd|insert (?:facebook )?copy)\]?|lorem ipsum)$",
    re.IGNORECASE,
)

EXPECTED_REVIEW_CHECKS = [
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
EXPECTED_RECEIPT_FIELDS = [
    "episode",
    "source_channel",
    "release_state",
    "source_video_path",
    "source_video_sha256",
    "captions_srt_path",
    "captions_srt_sha256",
    "review_status_sha256",
    "rights_gate_state",
    "facebook_post_text",
    "draft_placeholder",
    # The release owner states its scene variety from the rendered video. A
    # source whose frames are one repeated picture is a slideshow, and Facebook's
    # sound-off-first feed shows it as a still image.
    "scene_image_sha256s",
]
EXPECTED_OWNERSHIP_BOUNDARY = {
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
EXPECTED_ACCEPTANCE = {
    "source_channel": "CH2",
    "release_state": "READY",
    "review_checks": "every value must be exactly pass and release_ready must be true",
    "rights_gate_state": "VERIFIED",
    "paths_must_resolve_inside_repository": True,
    "file_hashes_must_be_recomputed": True,
    "facebook_post_text_must_be_nonempty_and_nonplaceholder": True,
    "draft_placeholder": False,
    "scene_image_sha256s": (
        "at least two distinct 64-hex hashes: a source whose frames are one repeated "
        "picture is a slideshow, which Facebook's sound-off-first feed shows as a "
        "still image. The release owner measures this from the rendered video; "
        "Facebook must not infer or invent it."
    ),
}
EPISODE_MEDIA_ROOT = PurePosixPath("toonbaazi/production/episodes/tb-s01e01")
CH2_INBOX_ROOT = PurePosixPath("runtime/ch2-autopilot/inbox")

if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from scripts import rights_clearance_gate  # noqa: E402


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _safe_file(root: Path, value: Any) -> Path | None:
    """Resolve one canonical repository-relative regular file without links."""
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        return None
    pure = PurePosixPath(value)
    if (
        pure.is_absolute()
        or ".." in pure.parts
        or not pure.parts
        or pure.as_posix() != value
    ):
        return None
    try:
        if root.is_symlink():
            return None
        root_real = root.resolve(strict=True)
        cursor = root_real
        for index, part in enumerate(pure.parts):
            cursor = cursor / part
            info = cursor.lstat()
            if stat.S_ISLNK(info.st_mode):
                return None
            if index < len(pure.parts) - 1 and not stat.S_ISDIR(info.st_mode):
                return None
        if not stat.S_ISREG(cursor.lstat().st_mode):
            return None
        resolved = cursor.resolve(strict=True)
        if not resolved.is_relative_to(root_real):
            return None
        return resolved
    except (OSError, RuntimeError, ValueError):
        return None


def _read_repo_json(root: Path, value: str) -> tuple[dict[str, Any] | None, bytes | None, Path | None]:
    path = _safe_file(root, value)
    if path is None:
        return None, None, None
    try:
        if path.stat().st_size > MAX_JSON_BYTES:
            return None, None, path
        raw = path.read_bytes()
        document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        return None, None, path
    return (document, raw, path) if isinstance(document, dict) else (None, raw, path)


def validate_source_release_contract(root: Path = ROOT) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate the fixed release contract and its team/source boundary."""
    contract, _raw, _path = _read_repo_json(Path(root), CONTRACT_REL)
    if contract is None:
        return None, ["Facebook source-release contract is missing or invalid"]
    failures: list[str] = []
    if (
        contract.get("schema") != "CH2_FACEBOOK_SOURCE_RELEASE_CONTRACT_V1"
        or contract.get("version") != 1
        or contract.get("receipt_path") != RECEIPT_REL
        or contract.get("source_channel") != "CH2"
        or contract.get("required_receipt_schema") != "CH2_FACEBOOK_SOURCE_RELEASE_V1"
    ):
        failures.append("Facebook source-release contract identity or CH2 scope is invalid")
    if contract.get("required_review_checks") != EXPECTED_REVIEW_CHECKS:
        failures.append("Facebook source-release contract review set is not the exact CH2 release set")
    if contract.get("required_fields") != EXPECTED_RECEIPT_FIELDS:
        failures.append("Facebook source-release contract receipt fields are incomplete or changed")
    if contract.get("ownership_boundary") != EXPECTED_OWNERSHIP_BOUNDARY:
        failures.append("Facebook source-release contract must preserve separate team/tool/queue ownership")
    if contract.get("acceptance") != EXPECTED_ACCEPTANCE:
        failures.append("Facebook source-release acceptance rules are incomplete or changed")
    return (contract if not failures else None), failures


def _sha256_file(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _valid_video_path(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    pure = PurePosixPath(value)
    if pure.suffix.casefold() not in {".mp4", ".mov", ".mkv"}:
        return False
    return pure.is_relative_to(EPISODE_MEDIA_ROOT) or (
        pure.parent == CH2_INBOX_ROOT and pure.stem == EPISODE
    )


def _valid_captions_path(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    pure = PurePosixPath(value)
    return pure.is_relative_to(EPISODE_MEDIA_ROOT) and pure.suffix.casefold() == ".srt"


def _verified_rights_gate(root: Path) -> bool:
    try:
        report, _failures = rights_clearance_gate.evaluate(root)
    except Exception:  # noqa: BLE001 - an unavailable gate is a closed hold
        return False
    return (
        isinstance(report, dict)
        and report.get("ok") is True
        and report.get("state") == "VERIFIED"
        and report.get("full_rights_cleared") is True
        and report.get("publish_authorized") is False
        and type(report.get("items_verified")) is int
        and report["items_verified"] > 0
    )


def eligible_source_assets(root: Path = ROOT) -> list[dict[str, Any]]:
    """Return only a source bound to the exact CH2 review, rights, and media bytes."""
    root = Path(root)
    contract, contract_failures = validate_source_release_contract(root)
    if contract is None or contract_failures:
        return []

    receipt, receipt_raw, _receipt_path = _read_repo_json(root, contract["receipt_path"])
    if receipt is None or receipt_raw is None:
        return []
    required_fields = set(contract["required_fields"])
    if not required_fields.issubset(receipt):
        return []
    if (
        receipt.get("schema") != contract["required_receipt_schema"]
        or receipt.get("episode") != EPISODE
        or receipt.get("source_channel") != "CH2"
        or receipt.get("release_state") != "READY"
        or receipt.get("rights_gate_state") != "VERIFIED"
        or receipt.get("draft_placeholder") is not False
        or not isinstance(receipt.get("source_video_sha256"), str)
        or not SHA256_RE.fullmatch(receipt["source_video_sha256"])
        or not isinstance(receipt.get("captions_srt_sha256"), str)
        or not SHA256_RE.fullmatch(receipt["captions_srt_sha256"])
        or not isinstance(receipt.get("review_status_sha256"), str)
        or not SHA256_RE.fullmatch(receipt["review_status_sha256"])
    ):
        return []

    # Presence is not variety. A receipt listing the same picture several times
    # satisfies "a list of hashes exists" while showing one still for the whole
    # clip, which is exactly the failure the premium score used to hide.
    scene_hashes = receipt.get("scene_image_sha256s")
    if (
        not isinstance(scene_hashes, list)
        or any(not isinstance(h, str) or not SHA256_RE.fullmatch(h) for h in scene_hashes)
        or len(set(scene_hashes)) < 2
    ):
        return []

    review, review_raw, _review_path = _read_repo_json(root, REVIEW_REL)
    if review is None or review_raw is None:
        return []
    checks = review.get("checks")
    if (
        review.get("version") != 1
        or review.get("episode") != EPISODE
        or review.get("release_ready") is not True
        or not isinstance(checks, dict)
        or set(checks) != set(contract["required_review_checks"])
        or any(value != "pass" for value in checks.values())
        or hashlib.sha256(review_raw).hexdigest() != receipt["review_status_sha256"]
    ):
        return []

    video_rel = receipt.get("source_video_path")
    captions_rel = receipt.get("captions_srt_path")
    if not _valid_video_path(video_rel) or not _valid_captions_path(captions_rel):
        return []
    video_path = _safe_file(root, video_rel)
    captions_path = _safe_file(root, captions_rel)
    if video_path is None or captions_path is None:
        return []
    try:
        if video_path.stat().st_size <= 0 or captions_path.stat().st_size <= 0:
            return []
    except OSError:
        return []
    source_video_sha256 = _sha256_file(video_path)
    captions_srt_sha256 = _sha256_file(captions_path)
    if (
        source_video_sha256 != receipt["source_video_sha256"]
        or captions_srt_sha256 != receipt["captions_srt_sha256"]
    ):
        return []

    facebook_post_text = receipt.get("facebook_post_text")
    if (
        not isinstance(facebook_post_text, str)
        or not facebook_post_text.strip()
        or PLACEHOLDER_COPY_RE.fullmatch(facebook_post_text.strip())
    ):
        return []
    if not _verified_rights_gate(root):
        return []

    return [{
        "source_channel": "CH2",
        "episode": EPISODE,
        "source_video_path": video_rel,
        "source_video_sha256": source_video_sha256,
        "captions_srt_path": captions_rel,
        "captions_srt_sha256": captions_srt_sha256,
        "source_release_path": contract["receipt_path"],
        "source_release_sha256": hashlib.sha256(receipt_raw).hexdigest(),
        "facebook_post_text": facebook_post_text,
        "rights_cleared": True,
        "source_qc_state": "pass",
        # Scene-variety evidence, read from the CH2 receipt the release owner
        # wrote -- never invented here. Facebook's gate refuses a rendered
        # variant it cannot check for visual variety, and `premium_score` is not
        # a substitute: CH1 measured 100/100 on one image held for minutes.
        #
        # When the receipt predates this evidence the key stays absent rather
        # than being filled with anything, so the gate says "cannot check" and
        # the cross-post waits. A CH2 release that wants to reach Facebook must
        # carry it: see config/facebook-source-release-contract.json.
        "source_scene_image_sha256s": receipt.get("scene_image_sha256s"),
        "source_variety": receipt.get("source_variety"),
    }]


def build_manifest(root: Path = ROOT) -> dict[str, Any]:
    eligible = eligible_source_assets(root)
    return {
        "schema": "FACEBOOK_CROSSPOST_ELIGIBILITY_V1",
        "eligible_count": len(eligible),
        "eligible": eligible,
        "team_boundary": "FACEBOOK_TEAM_AND_TOOLCHAIN_SEPARATE_CH2_HASH_BOUND_RELEASE_ONLY",
        "external_network_calls": 0,
        "publishing_performed": False,
        "publish_authorized": False,
        "honesty_caveat": (
            "Only a separate CH2 receipt with exact passing CH2 review, matching media/review hashes, "
            "and the existing VERIFIED CH2 rights gate can be consumed. This is not publishing authority."
        ),
    }


def main() -> int:
    print(json.dumps(build_manifest(ROOT), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
