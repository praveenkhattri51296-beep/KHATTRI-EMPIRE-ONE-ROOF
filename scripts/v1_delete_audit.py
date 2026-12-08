#!/usr/bin/env python3
"""V1 Master §17: classify supplied metadata; never open, move or delete an item.

An independent inventory is an input, not created or authenticated here. No
provider access, credentials, local-drive scan, persistent HOLD, or executor.
Even an AUDIT_READY row is a candidate for review, not a mutation grant.
"""
from __future__ import annotations

import hashlib
import json
import re
import stat
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = "config/operator-command-contract.json"
RETENTION = "config/retention-policy.json"
SOURCE_REF = CONTRACT + "#ecosystem_index.canonical_source_of_truth.owner_rules_document"
DOC = "application/vnd.google-apps.document"
FOLDER = "application/vnd.google-apps.folder"
SAFE_TYPES = ("text/plain", "application/json", "application/octet-stream")
MAX_INVENTORY_AGE = timedelta(minutes=15)
SAFE_ID = re.compile(r"[A-Za-z0-9_-]{8,128}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
UTC_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)\Z")
PROTECTED_WORDS = ("archive", "backup", "checksum", "sha256", "vault", "finance", "financial",
                   "trading", "credential", "private-key", "secret", "token", "file-04", "file04")
PROTECTED_SUFFIXES = (".zip", ".docx", ".7z", ".tar", ".tgz", ".gz", ".bz2", ".xz", ".rar", ".bak",
                      ".sha256", ".pem", ".key", ".pfx", ".kdbx")
REFERENCE_ID_FIELDS = frozenset({"drive_id", "drive_file_id", "drive_parent_id", "drive_folder_id",
                                 "zip_drive_id", "sha256_file_drive_id", "readme_drive_id", "supersedes_drive_id"})


def _obj(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _match(pattern: re.Pattern, value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _version(value: object) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[1-9][0-9]{0,19}", value))


def _utc(value: object) -> datetime | None:
    if not _match(UTC_STAMP, value):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _reference_ids(index: dict) -> set[str]:
    # These are existing metadata references, not a directory or vault read.
    # Even historical or unverified indexed assets cannot be disposable here.
    pending = [index.get(key) for key in ("owner_rules_references", "vaults", "unverified_or_stale")]
    protected = set()
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            for key, item in value.items():
                if key in REFERENCE_ID_FIELDS and _match(SAFE_ID, item):
                    protected.add(item)
                elif isinstance(item, (list, dict)):
                    pending.append(item)
        elif isinstance(value, list):
            pending.extend(value)
    return protected


def _rules(operator: dict, retention: dict) -> tuple[dict, dict, dict, tuple[str, ...]]:
    index = _obj(_obj(operator).get("ecosystem_index"))
    pin = _obj(_obj(index.get("canonical_source_of_truth")).get("owner_rules_document"))
    rule = _obj(_obj(retention).get("section_17_audit"))
    route = _obj(rule.get("delete_folder"))
    cloud = _obj(_obj(retention).get("cloud"))
    locks = _obj(index.get("locks"))
    title = pin.get("name")
    names = cloud.get("protected_name_patterns")
    # A rename changes display metadata, not the exact object/parent/export pin.
    if not (isinstance(title, str) and 0 < len(title) <= 200 and title == title.strip() and title.isprintable()
            and pin.get("state") == "PINNED_TARGET_RULES_ONLY" and pin.get("authorizes_actions") is False
            and _match(SAFE_ID, pin.get("drive_file_id")) and _match(SAFE_ID, pin.get("drive_parent_id"))
            and pin.get("mime_type") == DOC and pin.get("export_mime_type") == "text/plain"
            and type(pin.get("export_size_bytes")) is int and 0 < pin["export_size_bytes"] <= 64_000
            and _match(SHA256, pin.get("export_sha256"))
            and locks.get("delete_off") is True and locks.get("wipe_off") is True
            and locks.get("trading_finance_access") is False
            and type(rule.get("section")) is int and rule["section"] == 17 and rule.get("source_ref") == SOURCE_REF
            and rule.get("mode") == "METADATA_REVIEW_ONLY" and rule.get("authorizes_move_or_delete") is False
            and type(rule.get("trash_more_than_days")) is int and rule["trash_more_than_days"] == 90
            and rule.get("protected_disposition") == "KEEP_IN_PLACE"
            and rule.get("requires_exact_source_and_complete_inventory") is True
            and rule.get("stale_advisory_disposition") == "RECOMPUTE_AFFECTED_ITEM_FROM_FRESH_EVIDENCE"
            and route.get("provider") == "google_drive" and route.get("name") == "Delete"
            and _match(SAFE_ID, route.get("id")) and _match(SAFE_ID, route.get("parent_id"))
            and len({pin["drive_file_id"], pin["drive_parent_id"], route["id"], route["parent_id"]}) == 4
            and retention.get("mode") == "fail-closed"
            and cloud.get("permanent_purge") is False and cloud.get("deletion") == "recoverable-trash-only"
            and isinstance(names, list) and 0 < len(names) <= 128
            and all(isinstance(n, str) and 0 < len(n) <= 128 and n == n.strip() and n.isprintable()
                    for n in names)
            and _obj(retention.get("laptop")).get("automatic_move_or_delete") is False):
        raise ValueError("section_17_policy_drift")
    return index, pin, route, (*PROTECTED_WORDS, *(name.casefold() for name in names))


def _observation_matches(meta: dict, *, item_id: str, parent: str, mime: str, name: str) -> bool:
    return (meta.get("id") == item_id and meta.get("parents") == [parent] and meta.get("name") == name
            and meta.get("mime_type") == mime and meta.get("trashed") is False)


def verify_source(pin: dict, metadata: dict, exported: bytes) -> bool:
    """Compare the exact provider observation and raw text/plain export."""
    return (type(exported) is bytes and len(exported) == pin["export_size_bytes"]
            and _observation_matches(metadata, item_id=pin["drive_file_id"], parent=pin["drive_parent_id"],
                                     mime=DOC, name=pin["name"])
            and hashlib.sha256(exported).hexdigest() == pin["export_sha256"])


def _retained_pin(item_id: object, record: dict) -> tuple[str, str, str] | None:
    kept = _obj(record.get("retained_copy"))
    kept_id, version, digest = kept.get("id"), kept.get("version"), kept.get("sha256")
    if (record.get("kind") == "exact_duplicate" and _match(SAFE_ID, item_id)
            and _version(record.get("version")) and record.get("unreferenced") is True
            and _match(SAFE_ID, kept_id) and kept_id != item_id and _version(version)
            and _match(SHA256, digest) and digest == record.get("sha256")
            and kept.get("retained_outside_delete_and_trash") is True):
        return kept_id, version, digest
    return None


def _conflicted_retained_ids(candidates: dict) -> set[str]:
    """Scope-complete inventory: one exact pin per keeper, never disposable."""
    pins: dict[str, tuple[str, str]] = {}
    conflicts = set()
    for item_id, record in candidates.items():
        proof = _retained_pin(item_id, _obj(record))
        if proof is None:
            continue
        kept_id, version, digest = proof
        key = (version, digest)
        if kept_id in candidates or pins.setdefault(kept_id, key) != key:
            conflicts.add(kept_id)
    return conflicts


def audit_items(operator: dict, retention: dict, *, master: dict, exported: bytes, delete_folder: dict,
                inventory: dict, items: list, now_utc: datetime) -> dict:
    """Recompute each verdict; previous advisory wait/ready states have no input role.

    inventory is a separately verified, scope-complete list of protected IDs
    and exact disposable item versions with checksums. It must be current;
    digest/field checks here do not authenticate the caller's attestation.
    """
    index, pin, route, protected_words = _rules(operator, retention)
    if not isinstance(items, list) or len(items) > 1000:
        raise ValueError("candidate_batch_required_or_too_large")
    source_ok = verify_source(pin, _obj(master), exported)
    route_ok = _observation_matches(_obj(delete_folder), item_id=route["id"], parent=route["parent_id"],
                                    mime=FOLDER, name="Delete")
    clock_ok = isinstance(now_utc, datetime) and now_utc.utcoffset() == timedelta(0)
    inventory = _obj(inventory)
    ids = inventory.get("protected_ids")
    candidates = inventory.get("disposable_versions")
    observed = _utc(inventory.get("observed_at_utc"))
    inventory_ok = (clock_ok and observed is not None and timedelta(0) <= now_utc - observed <= MAX_INVENTORY_AGE
                    and inventory.get("source_export_sha256") == pin["export_sha256"]
                    and inventory.get("delete_folder_id") == route["id"] and inventory.get("complete_for_scope") is True
                    and isinstance(ids, list) and len(ids) <= 20_000 and all(_match(SAFE_ID, i) for i in ids)
                    and isinstance(candidates, dict) and len(candidates) <= 20_000)
    protected = {pin["drive_file_id"], pin["drive_parent_id"], route["id"], route["parent_id"]}
    protected.update(_reference_ids(index))
    if inventory_ok:
        protected.update(ids)
    rows = [_obj(item) for item in items]
    identities = Counter(row["id"] for row in rows if _match(SAFE_ID, row.get("id")))
    retained_conflicts = _conflicted_retained_ids(candidates) if source_ok and route_ok and inventory_ok else set()

    def review(row: dict) -> tuple[str, str]:
        item_id = row.get("id")
        name = row.get("name")
        folded = name.casefold().rstrip(" .") if isinstance(name, str) else ""
        if ((_match(SAFE_ID, item_id) and item_id in protected) or row.get("protected") is True
                or any(word in folded for word in protected_words) or folded.endswith(PROTECTED_SUFFIXES)
                or row.get("mime_type") in (DOC, "application/zip",
                                             "application/vnd.openxmlformats-officedocument.wordprocessingml.document")):
            return "PROTECTED_KEEP", "protected_or_referenced"
        if not (source_ok and route_ok and inventory_ok and clock_ok):
            return "SCOPED_WAIT", "audit_evidence_unverified"
        if (not _match(SAFE_ID, item_id) or identities[item_id] != 1 or not folded or len(folded) > 240
                or any(c in folded for c in "/\\:\x00") or row.get("mime_type") not in SAFE_TYPES
                or row.get("parents") != [route["id"]] or not _version(row.get("version"))
                or not _match(SHA256, row.get("sha256")) or type(row.get("trashed")) is not bool):
            return "SCOPED_WAIT", "item_identity_or_scope_unverified"
        record = _obj(candidates.get(item_id))
        if (record.get("version") != row["version"] or record.get("sha256") != row["sha256"]
                or record.get("unreferenced") is not True):
            return "SCOPED_WAIT", "exact_disposable_proof_missing"
        # A contradictory keeper claim affects both the keeper if proposed
        # as disposable and the duplicates which depend on it, in any batch.
        if item_id in retained_conflicts:
            return "SCOPED_WAIT", "retained_exact_copy_unverified"
        if record.get("kind") == "exact_duplicate":
            kept = _retained_pin(item_id, record)
            if kept is None or kept[0] in identities or kept[0] in retained_conflicts:
                return "SCOPED_WAIT", "retained_exact_copy_unverified"
        elif record.get("kind") != "owned_disposable_scratch":
            return "SCOPED_WAIT", "disposable_provenance_unverified"
        if row["trashed"]:
            when = _utc(row.get("trashed_at_utc"))
            if when is None or now_utc - when <= timedelta(days=90):
                return "SCOPED_WAIT", "verified_trash_age_not_over_90_days"
        return "AUDIT_READY", "review_only_no_mutation"

    verdicts = [dict(zip(("state", "reason"), review(item))) for item in rows]
    return {"mode": "METADATA_REVIEW_ONLY", "source_matches_pin": source_ok, "delete_folder_matches_pin": route_ok,
            "items": verdicts, "counts": dict(sorted(Counter(item["state"] for item in verdicts).items())),
            "mutation_authorized": False}


def _config_bytes(root: Path, rel: str) -> bytes:
    path = root / rel
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        plain = (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 if part == path
                 else stat.S_ISDIR(info.st_mode))
        if not plain or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
            raise ValueError("config_path_unsafe")
    with path.open("rb") as stream:
        data = stream.read(128_001)
    if len(data) > 128_000:
        raise ValueError("config_too_large")
    return data


def _unique_config_fields(pairs: list[tuple[str, object]]) -> dict:
    doc = dict(pairs)
    if len(doc) != len(pairs):
        raise ValueError("duplicate_config_field")
    return doc


def _reject_config_constant(_token: str) -> None:
    raise ValueError("non_json_config_constant")


def check_config(root: Path = ROOT) -> dict:
    """Validate the two checked-in root/kit contracts, not an installed kit."""
    values = []
    for rel in (CONTRACT, RETENTION):
        raw = _config_bytes(root, rel)
        if raw != _config_bytes(root, f"kit-source-v11.23/app/{rel}"):
            raise ValueError("repo_kit_mirror_drift")
        # Equal bytes do not resolve contradictory fields within those bytes.
        values.append(json.loads(raw, object_pairs_hook=_unique_config_fields,
                                 parse_constant=_reject_config_constant))
    _rules(*values)
    # Fixed (2026-12-08): this returned no `ok` key at all, so every scheduler
    # that reads the standard verdict shape scored this agreed gate as failing
    # while its own report said SECTION_17_CONFIG_SYNCED. `ok` here means only
    # "the two checked-in contracts agree and their rules hold" -- it is not a
    # readiness claim and it does not authorize anything.
    return {"ok": True, "state": "SECTION_17_CONFIG_SYNCED", "mode": "METADATA_REVIEW_ONLY",
            "live_readiness_verified": False, "mutation_authorized": False}


if __name__ == "__main__":
    try:
        print(json.dumps(check_config(), sort_keys=True))
    except (OSError, ValueError, TypeError, AttributeError):
        print(json.dumps({"state": "SECTION_17_CONFIG_DRIFT", "mutation_authorized": False}))
        raise SystemExit(1) from None
