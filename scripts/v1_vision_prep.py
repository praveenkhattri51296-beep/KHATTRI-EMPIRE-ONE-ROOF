#!/usr/bin/env python3
"""Read-only bounded V1 vision projection, never a runtime or approval gate."""
from __future__ import annotations

import hashlib
import json
import math
import os
import stat
from pathlib import Path

# Reuse the builder's canonical policy list; never maintain a second release list.
# Direct CLI execution puts scripts/ rather than the repository on sys.path.
import sys
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_laptop_kit import MIRRORED_POLICY_RELS
from scripts.ch1_launch_schedule_gate import ASSETS_REL
from autopilot.safety import stop_requested

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    "autonomy": "config/autonomy-engineering.json",
    "intervention": "config/owner-intervention-budget.json",
    "bridge": "config/laptop-owner-approval-bridge-contract.json",
    "mesh": "config/trinetra-sovereign-mesh-contract.json",
    "episodes": "toonbaazi/production/next-episode-autopilot.json",
    "naming": "config/supreme-v1-naming.json",
    "ch1_assets": ASSETS_REL.as_posix(),
}
for _relative in MIRRORED_POLICY_RELS:
    if _relative not in SOURCES.values():
        SOURCES["builder_policy:" + _relative] = _relative
MIRRORS = {label: "kit-source-v11.23/app/" + relative
           for label, relative in SOURCES.items() if label not in {"episodes", "naming"}}
LIMIT = 256 * 1024


class PrepHeld(ValueError):
    """No usable consolidation snapshot may be emitted."""


def stopped(root: Path) -> bool:
    return stop_requested(root)[0]


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise PrepHeld("non-finite JSON number refused")
    return number


def _reject_constant(value):
    raise PrepHeld("non-finite JSON constant refused")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise PrepHeld("duplicate source key")
        result[key] = value
    return result


def _section(source, key, kind):
    value = source.get(key)
    if not isinstance(value, kind) or not value:
        raise PrepHeld("missing or malformed source section")
    return value


def _read_source(path: Path) -> bytes:
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise PrepHeld("linked source refused")
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                getattr(info, "st_file_attributes", 0) & 0x400):
            raise PrepHeld("non-regular or linked source refused")
        if info.st_size > LIMIT:
            raise PrepHeld("source size limit")
        # Bound the open itself too: a regular file may have been swapped for
        # a FIFO or link since lstat. Available flags are platform-specific;
        # descriptor validation still precedes every content read.
        flags = (os.O_RDONLY | getattr(os, 'O_BINARY', 0)
                 | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or
                    (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino)):
                raise PrepHeld("source changed during open")
            raw = stream.read(LIMIT + 1)
            after = os.fstat(stream.fileno())
            fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns", "st_nlink")
            current = path.lstat()
            if (len(raw) != info.st_size
                    or any(getattr(info, key) != getattr(after, key) for key in fields)
                    or any(getattr(info, key) != getattr(current, key) for key in fields)):
                raise PrepHeld("source changed during read")
    except OSError as exc:
        raise PrepHeld("source unavailable or invalid") from exc
    if len(raw) > LIMIT:
        raise PrepHeld("source size limit")
    return raw


def build_snapshot(root: Path = ROOT) -> dict:
    if stopped(root):
        raise PrepHeld("STOP active")
    documents, pins = {}, {}
    for label, relative in SOURCES.items():
        if stopped(root):
            raise PrepHeld("STOP active")
        path = root / relative
        # Only fixed repository contracts, no discovery or personal source scan.
        raw = _read_source(path)
        try:
            document = json.loads(raw, object_pairs_hook=_unique,
                                  parse_constant=_reject_constant,
                                  parse_float=_finite_float)
        except PrepHeld:
            # Preserve deliberate duplicate/nonfinite diagnostics from hooks.
            raise
        except (OSError, ValueError, RecursionError) as exc:
            # JSON integer conversion limits raise plain ValueError, not
            # JSONDecodeError. Do not crash or relax interpreter safety limits.
            raise PrepHeld("source unavailable or invalid") from exc
        if not isinstance(document, dict):
            raise PrepHeld("unsupported source schema")
        # The five projected contracts use v1. Additional builder policies have
        # their own schemas (including unversioned schedule and retention v2).
        # They are byte-compared, not reinterpreted by this helper.
        version_key = "schema" if label == "ch1_assets" else "version"
        if not label.startswith("builder_policy:") and (
                type(document.get(version_key)) is not int or document[version_key] != 1):
            raise PrepHeld("unsupported source schema")
        documents[label] = document
        pins[relative] = hashlib.sha256(raw).hexdigest()

    mirror_pins = {}
    for label, relative in MIRRORS.items():
        if stopped(root):
            raise PrepHeld("STOP active")
        raw = _read_source(root / relative)
        digest = hashlib.sha256(raw).hexdigest()
        if digest != pins[SOURCES[label]]:
            raise PrepHeld("root/kit policy mirror drift")
        mirror_pins[relative] = digest

    naming = documents["naming"]
    if (naming.get("canonical_display_name") != "KHATTRI SUPREME V1" or
            naming.get("canonical_slug") != "KHATTRI-SUPREME-V1"):
        raise PrepHeld("canonical naming change requires review")
    boundaries = _section(naming, "boundaries", dict)
    if any(boundaries.get(key) is not False for key in (
            "network_calls", "real_money_access", "trading_finance_access",
            "ch2_unlock", "permanent_deletion", "external_publish")):
        raise PrepHeld("naming safety boundary drift")
    drive = _section(naming, "drive", dict)
    layout = _section(drive, "layout", list)
    names, orders, folder_ids = [], [], []
    for row in layout:
        if not isinstance(row, dict) or any(
                not isinstance(row.get(key), str) or not row[key].strip()
                for key in ("name", "order", "folder_id", "job")):
            raise PrepHeld("invalid naming layout")
        names.append(row["name"])
        orders.append(row["order"])
        folder_ids.append(row["folder_id"])
    if (len(set(names)) != len(names) or len(set(orders)) != len(orders) or
            len(set(folder_ids)) != len(folder_ids) or orders != sorted(orders)):
        raise PrepHeld("ambiguous naming layout")
    retention = _section(naming, "retention", dict)
    protected = _section(retention, "protected", list)
    if any(not isinstance(item, str) or not item.strip() for item in protected):
        raise PrepHeld("invalid protected folder labels")
    kit = _section(naming, "kit", dict)
    if (kit.get("wrapper") != "KHATTRI-SUPREME-V1" or
            kit.get("legacy_wrapper") != "Khattri-Sovereign-Core-v11"):
        raise PrepHeld("kit alias change requires review")

    autonomy = documents["autonomy"]
    adopted = _section(autonomy, "adopted", dict)
    deferred = _section(autonomy, "deferred_until_measured_need", dict)
    if (any(not isinstance(value, dict) for value in adopted.values()) or
            any(not isinstance(value, str) or not value for value in deferred.values())):
        raise PrepHeld("malformed feature classification")
    if set(adopted) & set(deferred):
        raise PrepHeld("ambiguous adopted/deferred classification")
    intervention = documents["intervention"]
    if any(intervention.get(key) is not False for key in (
            "repeated_prompting", "manual_routine_work_allowed", "secret_collection_allowed")):
        raise PrepHeld("owner intervention safety drift")
    stages = _section(documents["episodes"], "stages", list)
    stage_rows, ids = [], set()
    for index, stage in enumerate(stages, 1):
        if not isinstance(stage, dict):
            raise PrepHeld("malformed episode stage")
        stage_id = stage.get("id")
        evidence = stage.get("required_evidence")
        if (type(stage.get("order")) is not int or stage["order"] != index or
                not isinstance(stage_id, str) or not stage_id or stage_id in ids or
                not isinstance(evidence, list) or not evidence or
                any(not isinstance(item, str) or not item for item in evidence)):
            raise PrepHeld("ambiguous episode sequence or evidence")
        ids.add(stage_id)
        stage_rows.append({"order": index, "id": stage_id,
                           "required_evidence_labels": evidence,
                           # Lossless source data, not an executable recipe or
                           # verified evidence. Keep owners, thresholds and
                           # unknown extensions rather than reconstructing them.
                           "source_stage_contract": stage,
                           "evidence_verified": False, "advance_authorized": False})
    bridge = documents["bridge"]
    if (bridge.get("state") != "CONTRACT_READY_NO_DEVICE_AGENT_NO_REMOTE_ACCESS" or
            documents["mesh"].get("state") != "DESIGNED_NOT_DEPLOYED"):
        raise PrepHeld("device design state requires separate review")
    # Earlier contracts/mirrors may change while later inputs are checked.
    # Revalidate this fixed bounded inventory before emitting its projection;
    # this is a readback, not an atomic filesystem transaction or live proof.
    for relative, expected in {**pins, **mirror_pins}.items():
        if stopped(root):
            raise PrepHeld("STOP active")
        if hashlib.sha256(_read_source(root / relative)).hexdigest() != expected:
            raise PrepHeld("source changed before snapshot")
    if stopped(root):
        raise PrepHeld("STOP active")
    return {
        "schema": "v1-vision-prep-v1", "state": "PREP_ONLY_HOLD",
        "source_pins": pins, "kit_mirror_pins": mirror_pins,
        # Preserve every parsed contract field, not merely selected labels.
        # These values are untrusted source data, never executable instructions
        # or grants; source_pins bind the original byte representation.
        "source_contracts_not_execution": {relative: documents[label]
                                           for label, relative in SOURCES.items()},
        "root_kit_policy_bytes_match": True,
        "naming_contract_not_observed_cloud_layout": {
            "display_name": naming["canonical_display_name"],
            "kit_wrapper": kit["wrapper"], "legacy_kit_wrapper": kit["legacy_wrapper"],
            "folder_jobs": [{key: row[key] for key in ("order", "name", "job")} for row in layout],
            "protected_folder_labels": protected,
            "old_version_policy": retention.get("old_versions"),
            "junk_policy": retention.get("junk"),
            "rename_delete_or_trash_authorized": False,
        },
        "adopted_control_labels_not_live_proof": sorted(adopted),
        "deferred_features_not_activation_tasks": deferred,
        "episode_sequence_not_execution_queue": stage_rows,
        "owner_reserved_decision_classes": sorted(_section(intervention, "approval_classes", dict)),
        "bridge_state": bridge["state"], "mesh_state": documents["mesh"]["state"],
        "review_trigger": _section(autonomy, "measurement_review", dict).get("next_review_trigger"),
        "vision_completion_percent": None, "release_credit": 0,
        "all_historical_sources_reviewed": False,
        "manual_owner_task_assigned": False, "execution_authorized": False,
        "external_mutation_authorized": False,
    }


def main() -> int:
    try:
        report = build_snapshot()
    except PrepHeld as exc:
        print(json.dumps({"state": "HOLD", "reason": str(exc), "execution_authorized": False}))
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
