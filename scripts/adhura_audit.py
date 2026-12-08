#!/usr/bin/env python3
"""Find what is incomplete in what ALREADY EXISTS.

Scans the committed state/config/production JSON and flags every concrete
incompleteness: null values, empty containers, placeholder flags, TODO markers,
false authorisations and stale timestamps. No estimation, no guesses.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime.now(timezone.utc)
STALE = NOW - timedelta(days=30)
PLACEHOLDER_WORDS = ("TODO", "FIXME", "PLACEHOLDER", "TBD", "coming soon",
                     "not implemented", "not configured", "not wired")

SCOPES = {
    "state": sorted((ROOT / "state").glob("*.json")),
    "config": sorted((ROOT / "config").glob("*.json")),
    "toonbaazi_production": sorted((ROOT / "toonbaazi" / "production").glob("*.json")),
}

findings: dict[str, list[dict]] = {}


def walk(node, path=""):
    """Yield (path, value) for the leaves that look incomplete."""
    if isinstance(node, dict):
        for key, value in node.items():
            sub = f"{path}.{key}" if path else key
            if value is None:
                yield ("null", sub, None)
            elif isinstance(value, (dict, list)):
                if len(value) == 0:
                    yield ("empty", sub, type(value).__name__)
                else:
                    yield from walk(value, sub)
            elif isinstance(value, str):
                lowered = value.lower()
                if any(word.lower() in lowered for word in PLACEHOLDER_WORDS):
                    yield ("placeholder_text", sub, value[:80])
            elif value is False:
                yield ("false", sub, False)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            sub = f"{path}[{index}]"
            if value is None:
                yield ("null", sub, None)
            elif isinstance(value, (dict, list)):
                if len(value) == 0:
                    yield ("empty", sub, type(value).__name__)
                else:
                    yield from walk(value, sub)
            elif isinstance(value, str):
                lowered = value.lower()
                if any(word.lower() in lowered for word in PLACEHOLDER_WORDS):
                    yield ("placeholder_text", sub, value[:80])


for scope, files in SCOPES.items():
    rows = []
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rows.append({"file": str(path.relative_to(ROOT)), "error": "unreadable"})
            continue
        issues: list[dict] = []
        counts: dict[str, int] = {}
        for kind, where, sample in walk(data):
            counts[kind] = counts.get(kind, 0) + 1
            if len(issues) < 6:
                issues.append({"kind": kind, "at": where, "sample": sample})
        if counts:
            rows.append({"file": str(path.relative_to(ROOT)),
                         "counts": counts,
                         "total": sum(counts.values()),
                         "examples": issues})
    findings[scope] = rows

# Staleness across every state snapshot.
stale = []
for path in sorted((ROOT / "state").glob("*.json")):
    data = None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        continue
    if not isinstance(data, dict):
        continue
    stamp = None
    for key in ("generated_at_utc", "updated_at_utc", "updated_at", "observed_at_utc",
                "checked_at_utc", "generated_at"):
        if isinstance(data.get(key), str):
            stamp = data[key]
            break
    if not stamp:
        continue
    try:
        parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        continue
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if parsed < STALE:
        stale.append({"file": str(path.relative_to(ROOT)),
                      "stamp": stamp,
                      "age_days": (NOW - parsed).days})

totals = {}
for scope, rows in findings.items():
    agg: dict[str, int] = {}
    for row in rows:
        for kind, value in (row.get("counts") or {}).items():
            agg[kind] = agg.get(kind, 0) + value
    totals[scope] = agg

report = {
    "schema": "KHATTRI_ADHURA_AUDIT_V1",
    "generated_at_utc": NOW.isoformat(),
    "question": "What is incomplete in what already exists?",
    "files_scanned": {k: len(v) for k, v in findings.items()},
    "totals": totals,
    "stale_state_files": stale,
    "detail": findings,
    "read_this": (
        "Every row is a real key in a real committed file. 'null' means a value "
        "was never supplied, 'empty' means a container was never filled, "
        "'placeholder_text' means the file itself says it is not implemented, "
        "'false' means an authorisation or capability is off."
    ),
    "truth": (
        "This audit does not fix anything. It only names what is missing inside "
        "files that already exist."
    ),
}
out = ROOT / "reports" / "adhura-audit.json"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(report, indent=2), encoding="utf-8")
print(json.dumps({
    "files_scanned": report["files_scanned"],
    "totals": totals,
    "stale": len(stale),
    "written": str(out.relative_to(ROOT)),
}, indent=2))
