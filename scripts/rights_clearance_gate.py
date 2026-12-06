#!/usr/bin/env python3
"""Fail-closed exact-asset rights clearance gate for active EP01."""

from __future__ import annotations
import hashlib, json, re, sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "toonbaazi/production/rights-clearance-contract.json"
REPORT = ROOT / "reports/rights-clearance-gate.json"
SHA = re.compile(r"^[a-f0-9]{64}$")
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from scripts.v1_release_evidence import (
    _read as _read_bounded,
    _object as _strict_object,
    MAX_FILE,
)

# Rights-clearance inputs are small JSON documents and inventory receipts; keep
# the original tight bound instead of the larger evidence-tree file cap.
RIGHTS_INPUT_MAX_BYTES = 2_000_000


def load(p):
    return _strict_object(_read_bounded(Path(p).absolute(), RIGHTS_INPUT_MAX_BYTES)[0])


def digest(p):
    return hashlib.sha256(_read_bounded(Path(p).absolute(), RIGHTS_INPUT_MAX_BYTES)[0]).hexdigest()


def forbidden_keys(value: Any, forbidden: set[str]) -> set[str]:
    """Inspect decoded JSON without recursion or mutating caller evidence."""
    hits = set()
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, dict):
            hits.update(forbidden.intersection(current))
            pending.extend(current.values())
        elif isinstance(current, list):
            pending.extend(current)
    return hits


def _blocked(base: dict, reason: str, present: bool | None) -> tuple[dict, list[str]]:
    """One fail-closed result shape for authority/presence/receipt failures."""
    fail = [reason]
    return {
        **base,
        "ok": False,
        "state": "BLOCKED",
        "present": present,
        "items_verified": 0,
        "failures": fail,
    }, fail


def evaluate(root: Path = ROOT) -> tuple[dict, list[str]]:
    base = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "episode": None,
        "candidate_sha256": None,
        "full_rights_cleared": False,
        "publish_authorized": False,
    }
    try:
        contract = load(root / "toonbaazi/production/rights-clearance-contract.json")
        selection = load(root / contract["candidate_source"])
        receipt_path = root / contract["receipt_path"]
        if not isinstance(contract["episode"], str) or not contract["episode"].strip():
            raise ValueError("invalid episode")
        candidate = selection["active_script_sha256"]
        if not isinstance(candidate, str) or not SHA.fullmatch(candidate):
            raise ValueError("invalid candidate")
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return _blocked(base, "rights authority inputs are invalid or unsafe", None)
    base.update(episode=contract["episode"], candidate_sha256=candidate)
    fail = []
    try:
        receipt_path.lstat()
    except FileNotFoundError:
        return {
            **base,
            "ok": True,
            "state": "PENDING",
            "present": False,
            "items_verified": 0,
            "failures": [],
            "truth": "No exact-asset rights receipt exists. Missing evidence remains pending, not clearance.",
        }, []
    except OSError:
        return _blocked(base, "rights receipt presence is unconfirmed", None)
    try:
        r = load(receipt_path)
    except (OSError, ValueError, RecursionError):
        return _blocked(base, "rights receipt is invalid JSON", True)
    if not isinstance(r, dict):
        return _blocked(base, "rights receipt must be an object", True)
    required = set(contract["required_categories"])
    categories = r.get("categories", {})
    if (
        type(r.get("schema")) is not int
        or r.get("schema") != 1
        or r.get("episode") != contract["episode"]
        or not isinstance(r.get("candidate_sha256"), str)
        or not SHA.fullmatch(r["candidate_sha256"])
        or r.get("candidate_sha256") != selection["active_script_sha256"]
    ):
        fail.append("schema, episode or exact candidate mismatch")
    if (
        not isinstance(categories, dict)
        or set(categories) != required
        or any(categories.get(k) is not True for k in required)
    ):
        fail.append("all six category declarations must be exactly true")
    inv_rel = r.get("final_inventory_path")
    safe_prefix = "toonbaazi/output/tb-s01e01/evidence/"
    inv_path = (
        root / inv_rel
        if isinstance(inv_rel, str)
        and inv_rel.startswith(safe_prefix)
        and ".." not in Path(inv_rel).parts
        else root / "__missing__"
    )
    inv = None
    if (
        not inv_path.is_file()
        or not isinstance(r.get("final_inventory_sha256"), str)
        or not SHA.fullmatch(r.get("final_inventory_sha256", ""))
    ):
        fail.append("final inventory missing or hash mismatch")
    else:
        try:
            raw, _ = _read_bounded(inv_path.absolute(), RIGHTS_INPUT_MAX_BYTES)
            if hashlib.sha256(raw).hexdigest() != r["final_inventory_sha256"]:
                fail.append("final inventory missing or hash mismatch")
            else:
                inv = _strict_object(raw)
        except (OSError, ValueError, RecursionError):
            fail.append("final inventory invalid or unsafe JSON")
    items = r.get("items", [])
    req_fields = set(contract["required_item_fields"])
    voice_fields = set(contract["voice_item_additional_fields"])
    seen = {}
    valid = 0
    if not isinstance(items, list) or not items:
        fail.append("rights items are missing")
        items = []
    forbidden = set(contract["privacy_forbidden_fields"])
    hits = forbidden_keys(r, forbidden)
    if hits:
        fail.append("forbidden private fields present: " + ",".join(sorted(hits)))
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            fail.append(f"item {i} is not an object")
            continue
        missing = req_fields - set(item)
        if missing:
            fail.append(f"item {i} missing fields: {','.join(sorted(missing))}")
            continue
        aid = item.get("asset_id")
        cat = item.get("category")
        basis = item.get("basis")
        if not isinstance(aid, str) or not aid or aid in seen:
            fail.append(f"item {i} asset id missing or duplicate")
        else:
            seen[aid] = item
        if (
            not isinstance(cat, str)
            or cat not in required
            or basis not in contract["allowed_basis"].get(cat, [])
        ):
            fail.append(f"item {i} category or basis invalid")
        if not isinstance(item.get("sha256"), str) or not SHA.fullmatch(
            item.get("sha256", "")
        ):
            fail.append(f"item {i} hash invalid")
        if not all(
            item.get(k) is True
            for k in (
                "commercial_youtube",
                "intended_territory_covered",
                "derivative_use_allowed",
            )
        ):
            fail.append(f"item {i} commercial scope incomplete")
        if not all(
            isinstance(item.get(k), str) and item[k].strip()
            for k in ("evidence_reference", "checked_at", "verifier_role")
        ):
            fail.append(f"item {i} evidence metadata incomplete")
        if cat == "voices":
            if voice_fields - set(item):
                fail.append(f"item {i} voice evidence incomplete")
            elif not all(
                isinstance(item[key], str) and item[key].strip()
                for key in (
                    "exact_take_id",
                    "performer_or_model_identity_reference",
                    "consent_or_model_license_reference",
                )
            ):
                fail.append(f"item {i} voice evidence references incomplete")
            elif any(
                type(item[key]) is not bool
                for key in (
                    "reference_voice_consent_required",
                    "reference_voice_consent_verified",
                )
            ):
                fail.append(f"item {i} reference consent declarations must be boolean")
            elif (
                item["reference_voice_consent_required"] is True
                and item["reference_voice_consent_verified"] is not True
            ):
                fail.append(f"item {i} required reference consent unverified")
        valid += 1
    if isinstance(inv, dict):
        assets = inv.get("assets", [])
        if not isinstance(assets, list):
            fail.append("final inventory assets must be a list")
            assets = []
        inventory = {
            x["asset_id"]: x
            for x in assets
            if isinstance(x, dict)
            and isinstance(x.get("asset_id"), str)
            and x["asset_id"].strip()
        }
        if not assets or len(inventory) != len(assets):
            fail.append("final inventory assets missing or duplicate")
        if set(inventory) != set(seen):
            fail.append("rights items do not exactly cover final inventory")
        for aid, row in inventory.items():
            item = seen.get(aid, {})
            if row.get("sha256") != item.get("sha256") or row.get(
                "category"
            ) != item.get("category"):
                fail.append(f"inventory binding mismatch: {aid}")
    else:
        fail.append("final inventory cannot be verified")
    ok = not fail
    return {
        **base,
        "ok": ok,
        "state": "VERIFIED" if ok else "BLOCKED",
        "present": True,
        "items_verified": valid if ok else 0,
        "full_rights_cleared": ok,
        "failures": fail,
        "truth": "VERIFIED binds every final inventory asset to exact-candidate, commercial-scope and evidence references; it never replaces owner approval or publish authorization.",
    }, fail


def main():
    report, fail = evaluate()
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
