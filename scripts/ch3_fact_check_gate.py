#!/usr/bin/env python3
"""CH3 source-evidence and citation-coverage gate (not a truth oracle).

This gate checks that each material claim in a CH3 draft maps to at least one
fresh, attributed source snapshot with a valid SHA-256. It does NOT fetch the
internet, prove that a source is accurate, or certify that a human has
independently fact-checked the claim. Its passing state is deliberately named
CITATION_COVERAGE_PASS_NOT_FACT_VERIFIED.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
MAX_SOURCE_AGE = timedelta(days=30)
MAX_FUTURE_SKEW = timedelta(minutes=5)
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def evaluate_evidence(evidence: Any, *, now: datetime | None = None) -> dict[str, Any]:
    failures: list[str] = []
    if now is None:
        now = datetime.now(timezone.utc)
    elif not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        failures.append("evaluation time must be a timezone-aware datetime")
        now = datetime.now(timezone.utc)
    else:
        now = now.astimezone(timezone.utc)
    if not isinstance(evidence, dict):
        return {
            "ok": False,
            "state": "BLOCKED",
            "failures": failures + ["source_evidence is missing or is not an object"],
            "fact_accuracy_verified": False,
        }
    if evidence.get("schema") != "CH3_SOURCE_EVIDENCE_V1":
        failures.append("source evidence schema must be CH3_SOURCE_EVIDENCE_V1")

    raw_sources = evidence.get("sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        raw_sources = []
        failures.append("at least one cited source snapshot is required")
    sources: dict[str, dict[str, Any]] = {}
    for index, source in enumerate(raw_sources):
        if not isinstance(source, dict):
            failures.append(f"source {index} is not an object")
            continue
        source_id = source.get("source_id")
        if not isinstance(source_id, str) or not source_id.strip() or source_id in sources:
            failures.append(f"source {index} has a missing or duplicate source_id")
            continue
        sources[source_id] = source
        url = source.get("url")
        try:
            parsed_url = urlparse(url) if isinstance(url, str) else None
            hostname = parsed_url.hostname if parsed_url else None
            if parsed_url:
                _ = parsed_url.port  # reject malformed port syntax
            has_embedded_credentials = bool(parsed_url and (parsed_url.username or parsed_url.password))
        except ValueError:
            parsed_url = None
            hostname = None
            has_embedded_credentials = False
        if (
            parsed_url is None
            or parsed_url.scheme != "https"
            or not hostname
            or has_embedded_credentials
        ):
            failures.append(f"source {source_id} must have an https URL without embedded credentials")
        if not isinstance(source.get("title"), str) or not source["title"].strip():
            failures.append(f"source {source_id} has no title")
        snapshot = source.get("snapshot_text")
        digest = source.get("content_sha256")
        if not isinstance(snapshot, str) or not snapshot.strip():
            failures.append(f"source {source_id} has no preserved snapshot_text")
        elif not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
            failures.append(f"source {source_id} has no valid content_sha256")
        elif hashlib.sha256(snapshot.encode("utf-8")).hexdigest() != digest:
            failures.append(f"source {source_id} content_sha256 does not match its snapshot_text")
        captured = _parse_time(source.get("captured_at_utc"))
        if captured is None:
            failures.append(f"source {source_id} captured_at_utc must be timezone-aware ISO-8601")
        else:
            age = now - captured
            if age < -MAX_FUTURE_SKEW:
                failures.append(f"source {source_id} timestamp is in the future")
            elif age > MAX_SOURCE_AGE:
                failures.append(f"source {source_id} is older than {MAX_SOURCE_AGE.days} days")

    raw_claims = evidence.get("claims")
    if not isinstance(raw_claims, list) or not raw_claims:
        raw_claims = []
        failures.append("at least one sourced claim is required")
    seen_claims: set[str] = set()
    for index, claim in enumerate(raw_claims):
        if not isinstance(claim, dict):
            failures.append(f"claim {index} is not an object")
            continue
        claim_id = claim.get("claim_id")
        if not isinstance(claim_id, str) or not claim_id.strip() or claim_id in seen_claims:
            failures.append(f"claim {index} has a missing or duplicate claim_id")
            continue
        seen_claims.add(claim_id)
        if not isinstance(claim.get("text"), str) or not claim["text"].strip():
            failures.append(f"claim {claim_id} has no text")
        refs = claim.get("source_ids")
        if not isinstance(refs, list) or not refs:
            failures.append(f"claim {claim_id} has no source_ids")
        elif any(not isinstance(source_id, str) or source_id not in sources for source_id in refs):
            failures.append(f"claim {claim_id} references an unknown source")

    ok = not failures
    return {
        "ok": ok,
        "state": "CITATION_COVERAGE_PASS_NOT_FACT_VERIFIED" if ok else "BLOCKED",
        "failures": failures,
        "source_count": len(sources),
        "claim_count": len(seen_claims),
        "fact_accuracy_verified": False,
        "truth": "Passing verifies only source attribution, freshness and citation coverage; it is not independent verification of factual accuracy.",
    }


def evaluate_asset(asset: Any, *, now: datetime | None = None) -> dict[str, Any]:
    if not isinstance(asset, dict):
        return evaluate_evidence(None, now=now)
    return evaluate_evidence(asset.get("source_evidence"), now=now)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(json.dumps({"ok": False, "state": "BLOCKED", "failures": ["usage: ch3_fact_check_gate.py <draft.json>"]}, indent=2))
        return 2
    try:
        asset = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "state": "BLOCKED", "failures": [f"unreadable draft: {type(exc).__name__}"]}, indent=2))
        return 2
    report = evaluate_asset(asset)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
