#!/usr/bin/env python3
"""Compare caller-supplied CH1 provider metadata with the local selection pins.

This is an offline comparator, not a Drive/Dropbox client. Input authenticity,
observation freshness, provider availability, and continuous monitoring are
always unverified. No provider credentials or cloud writes are used.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from autopilot.safety import stop_requested  # noqa: E402
from scripts.ch1_continuity import (ASSET_KEYS, MAX_ASSET_BYTES, SHA256, _parse_json,  # noqa: E402
                                    _read_document, load_pins)

DRIVE_PARENT = "1USuEY7v_jBfm9CbQsJ1g5DDen2rHU3UH"
DROPBOX_PARENT = "/trill-immortal-ecosystem-brain/04-channel-firewalls/ch1-unfortunatelyhuman/01-youtube"
SCOPE = "selected_ch1_provider_metadata_only"
ROW_FIELDS = {
    "drive": frozenset({"key", "id", "name", "size", "sha256", "parent_id", "trashed", "content_read_only"}),
    "dropbox": frozenset({"key", "id", "name", "size", "content_hash", "path_lower", "tag"}),
}


class InvalidObservation(ValueError):
    """Caller input is malformed or ambiguous, never a provider-health finding."""


def _invalid(reason: str = "INPUT_INVALID") -> dict[str, Any]:
    return {
        "schema": 1, "status": "INVALID", "reason": reason,
        "source_kind": None, "input_complete": False, "source_authenticated": False, "provider_contacted": False,
        "freshness": "UNVERIFIED", "continuous_monitoring_verified": False,
        "publication_authorized": False, "assets": {},
    }


def _short_string(value: Any, maximum: int) -> bool:
    return type(value) is str and 0 < len(value) <= maximum


def _valid_time(value: Any) -> bool:
    if value is None:
        return True
    if not _short_string(value, 40):
        return False
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is not None
    except (ValueError, OverflowError):
        return False


def _check_pins(pins: Any) -> None:
    # The CLI obtains pins from load_pins(), which also checks the file digest.
    # This shape check protects library callers from incomplete in-memory inputs;
    # it cannot authenticate a caller-supplied dictionary or running process.
    if type(pins) is not dict or set(pins) != set(ASSET_KEYS):
        raise InvalidObservation("PINS_INVALID")
    expected = {"key", "name", "bytes", "sha256", "dropbox_content_hash", "drive_id", "dropbox_id"}
    names: set[str] = set()
    drive_ids: set[str] = set()
    dropbox_ids: set[str] = set()
    for key in ASSET_KEYS:
        pin = pins[key]
        if (type(pin) is not dict or set(pin) != expected or pin["key"] != key
                or not _short_string(pin["name"], 200)
                or type(pin["bytes"]) is not int or not 0 < pin["bytes"] <= MAX_ASSET_BYTES
                or any(type(pin[field]) is not str or SHA256.fullmatch(pin[field]) is None
                       for field in ("sha256", "dropbox_content_hash"))
                or not _short_string(pin["drive_id"], 128)
                or not _short_string(pin["dropbox_id"], 128) or not pin["dropbox_id"].startswith("id:")):
            raise InvalidObservation("PINS_INVALID")
        name = pin["name"].casefold()
        if name in names or pin["drive_id"] in drive_ids or pin["dropbox_id"] in dropbox_ids:
            raise InvalidObservation("PINS_INVALID")
        names.add(name)
        drive_ids.add(pin["drive_id"])
        dropbox_ids.add(pin["dropbox_id"])


def _check_shape(doc: Any) -> None:
    if (type(doc) is not dict or set(doc) != {"schema", "channel", "scope", "source_kind",
                                                "captured_at", "clock", "providers"}
            or type(doc["schema"]) is not int or doc["schema"] != 1
            or doc["channel"] != "CH1" or doc["scope"] != SCOPE
            or doc["source_kind"] not in ("MANUALLY_TRANSCRIBED", "SYNTHETIC")
            or doc["clock"] != "UNVERIFIED" or not _valid_time(doc["captured_at"])
            or type(doc["providers"]) is not dict
            or set(doc["providers"]) != {"drive", "dropbox"}):
        raise InvalidObservation("DOCUMENT_SCHEMA")


def _validate_row(row: Any, provider: str) -> None:
    if type(row) is not dict or set(row) != ROW_FIELDS[provider]:
        raise InvalidObservation("ROW_SCHEMA")
    if (type(row["key"]) is not str or row["key"] not in ASSET_KEYS
            or not _short_string(row["id"], 128) or not _short_string(row["name"], 200)
            or type(row["size"]) is not int or not 0 <= row["size"] <= 100_000_000):
        raise InvalidObservation("ROW_FIELDS")
    digest = row["sha256"] if provider == "drive" else row["content_hash"]
    if type(digest) is not str or SHA256.fullmatch(digest) is None:
        raise InvalidObservation("HASH_FORMAT")
    if provider == "drive":
        if (not _short_string(row["parent_id"], 128) or type(row["trashed"]) is not bool
                or type(row["content_read_only"]) is not bool):
            raise InvalidObservation("DRIVE_FIELDS")
    elif not _short_string(row["path_lower"], 1024) or not _short_string(row["tag"], 32):
        raise InvalidObservation("DROPBOX_FIELDS")


def _issues(row: dict[str, Any], provider: str, pin: dict[str, Any]) -> list[str]:
    checks = [
        ("ID", row["id"] == pin[provider + "_id"]),
        ("NAME", row["name"] == pin["name"]),
        ("SIZE", row["size"] == pin["bytes"]),
    ]
    if provider == "drive":
        checks.extend([
            ("SHA256", row["sha256"] == pin["sha256"]),
            ("PARENT", row["parent_id"] == DRIVE_PARENT),
            ("TRASHED", row["trashed"] is False),
            ("CONTENT_RESTRICTION", row["content_read_only"] is True),
        ])
    else:
        checks.extend([
            ("CONTENT_HASH", row["content_hash"] == pin["dropbox_content_hash"]),
            ("PATH", row["path_lower"] == DROPBOX_PARENT + "/" + pin["name"].lower()),
            ("FILE_TAG", row["tag"] == "file"),
        ])
    return [name for name, ok in checks if not ok]


def compare(doc: Any, pins: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Compare supplied fields using load_pins() data; never assert authenticity.

    In-memory caller inputs and code are not authenticated by this function.
    The CLI obtains its baseline through load_pins()'s pinned-file digest check.
    """
    try:
        _check_shape(doc)
        _check_pins(pins)
        assets: dict[str, dict[str, dict[str, Any]]] = {}
        incomplete = False
        drift = False
        for provider in ("drive", "dropbox"):
            entry = doc["providers"][provider]
            if (type(entry) is not dict or set(entry) != {"complete", "items"}
                    or type(entry["complete"]) is not bool or type(entry["items"]) is not list
                    or len(entry["items"]) > len(ASSET_KEYS)):
                raise InvalidObservation("PROVIDER_SCHEMA")
            incomplete |= not entry["complete"]
            rows: dict[str, dict[str, Any]] = {}
            for row in entry["items"]:
                _validate_row(row, provider)
                key = row["key"]
                if key in rows:
                    raise InvalidObservation("DUPLICATE_SELECTION")
                rows[key] = row
            provider_result = {}
            for key in ASSET_KEYS:
                row = rows.get(key)
                if row is None:
                    provider_result[key] = {"status": "NOT_OBSERVED", "issues": []}
                    incomplete = True
                else:
                    issues = _issues(row, provider, pins[key])
                    provider_result[key] = {"status": "REPORTED_DRIFT" if issues else "REPORTED_MATCH",
                                            "issues": issues}
                    drift |= bool(issues)
            assets[provider] = provider_result
        status = "REPORTED_DRIFT" if drift else "INCOMPLETE" if incomplete else "REPORTED_MATCH"
        return {
            "schema": 1, "status": status, "reason": None, "source_kind": doc["source_kind"],
            "input_complete": not incomplete, "source_authenticated": False, "provider_contacted": False,
            "freshness": "UNVERIFIED", "continuous_monitoring_verified": False,
            "publication_authorized": False, "assets": assets,
        }
    except InvalidObservation as exc:
        # Only a fixed diagnostic is emitted; no supplied names, paths or content.
        return _invalid(str(exc))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare untrusted CH1 provider metadata offline")
    parser.add_argument("--file", required=True, type=Path, help="bounded, caller-supplied JSON snapshot")
    args = parser.parse_args(argv)
    if stop_requested(ROOT)[0]:
        print(json.dumps({"schema": 1, "status": "STOPPED", "input_complete": False,
                          "provider_contacted": False, "publication_authorized": False}))
        return 2
    try:
        pins = load_pins()
        doc = _parse_json(_read_document(args.file))
        result = compare(doc, pins)
    except (OSError, ValueError, RecursionError):
        result = _invalid()
    print(json.dumps(result, separators=(",", ":"), ensure_ascii=True))
    return 0 if result["status"] == "REPORTED_MATCH" else 1


if __name__ == "__main__":
    raise SystemExit(main())
