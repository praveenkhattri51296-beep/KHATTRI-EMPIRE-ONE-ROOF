#!/usr/bin/env python3
"""Prepare a claim-to-source packet for an independent CH3 fact reviewer.

This local helper validates citation coverage, then packages claims with their
source IDs, titles, hash and capture time for a human reviewer. It never fetches
sources, decides whether a claim is true, records a reviewer verdict, or
authorizes publication. A returned packet is explicitly NOT_FACT_CHECKED.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
DRAFT_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}\Z")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _blocked(state: str, *, draft_id: str | None = None, failure_count: int = 0) -> dict[str, Any]:
    safe_id = draft_id if isinstance(draft_id, str) and DRAFT_ID_RE.fullmatch(draft_id) else None
    return {
        "schema": "CH3_INDEPENDENT_REVIEW_HANDOFF_V1",
        "state": state,
        "draft_id": safe_id,
        "source_count": 0,
        "claim_count": 0,
        "claims": [],
        "review": {
            "assignment_state": "NOT_ASSIGNED",
            "reviewer_id": None,
            "verdict": "NOT_REVIEWED",
            "independent_review_verified": False,
        },
        "fact_accuracy_verified": False,
        "publishing_authorized": False,
        "citation_gate_failure_count": max(0, min(failure_count, 10000)),
        "truth": "No factual verdict, reviewer approval, rights clearance, or publication authority is created by this handoff.",
    }


def _safe_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            return None
        # Query strings and fragments can contain access tokens or private
        # tracking values. Reviewers can use the original draft when needed.
        host = parsed.hostname.lower()
        if parsed.port is not None:
            host = f"{host}:{parsed.port}"
        return urlunsplit(("https", host, parsed.path, "", ""))
    except ValueError:
        return None


def build_review_packet(draft: Any, *, now: Any = None) -> dict[str, Any]:
    """Build a sanitized review handoff without treating coverage as fact-check."""
    if not isinstance(draft, dict) or draft.get("schema") != "CH3_RESEARCH_DRAFT_V1":
        return _blocked("BLOCKED_INVALID_DRAFT")
    draft_id = draft.get("draft_id")
    if not isinstance(draft_id, str) or not DRAFT_ID_RE.fullmatch(draft_id):
        return _blocked("BLOCKED_INVALID_DRAFT_ID")
    if draft.get("draft_placeholder") is not False or draft.get("source_channel") != "CH3":
        return _blocked("BLOCKED_DRAFT_NOT_READY_FOR_REVIEW", draft_id=draft_id)

    try:
        from scripts.ch3_fact_check_gate import evaluate_asset
    except ImportError:
        from ch3_fact_check_gate import evaluate_asset  # type: ignore[no-redef]

    coverage = evaluate_asset(draft, now=now)
    if coverage.get("ok") is not True:
        return _blocked(
            "BLOCKED_CITATION_COVERAGE",
            draft_id=draft_id,
            failure_count=len(coverage.get("failures", [])) if isinstance(coverage.get("failures"), list) else 0,
        )

    evidence = draft.get("source_evidence")
    source_rows = evidence.get("sources") if isinstance(evidence, dict) else None
    claim_rows = evidence.get("claims") if isinstance(evidence, dict) else None
    if not isinstance(source_rows, list) or not isinstance(claim_rows, list):
        return _blocked("BLOCKED_CITATION_COVERAGE", draft_id=draft_id)

    sources: dict[str, dict[str, Any]] = {
        row["source_id"]: row
        for row in source_rows
        if isinstance(row, dict) and isinstance(row.get("source_id"), str)
    }
    claims: list[dict[str, Any]] = []
    for claim in claim_rows:
        if not isinstance(claim, dict):
            return _blocked("BLOCKED_CITATION_COVERAGE", draft_id=draft_id)
        claim_id = claim.get("claim_id")
        claim_text = claim.get("text")
        source_ids = claim.get("source_ids")
        if (
            not isinstance(claim_id, str)
            or not isinstance(claim_text, str)
            or not isinstance(source_ids, list)
        ):
            return _blocked("BLOCKED_CITATION_COVERAGE", draft_id=draft_id)
        citations: list[dict[str, Any]] = []
        for source_id in source_ids:
            source = sources.get(source_id) if isinstance(source_id, str) else None
            if not isinstance(source, dict):
                return _blocked("BLOCKED_CITATION_COVERAGE", draft_id=draft_id)
            url = _safe_url(source.get("url"))
            title = source.get("title")
            digest = source.get("content_sha256")
            captured = source.get("captured_at_utc")
            if (
                url is None
                or not isinstance(title, str)
                or not isinstance(digest, str)
                or not isinstance(captured, str)
            ):
                return _blocked("BLOCKED_CITATION_COVERAGE", draft_id=draft_id)
            citations.append({
                "source_id": source_id,
                "title": title,
                "url_without_query_or_fragment": url,
                "content_sha256": digest,
                "captured_at_utc": captured,
            })
        claims.append({"claim_id": claim_id, "text": claim_text, "citations": citations})

    try:
        canonical_draft = json.dumps(draft, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        return _blocked("BLOCKED_INVALID_DRAFT", draft_id=draft_id)

    return {
        "schema": "CH3_INDEPENDENT_REVIEW_HANDOFF_V1",
        "state": "REVIEW_PACKET_READY_NOT_FACT_CHECKED",
        "draft_id": draft_id,
        "draft_sha256": hashlib.sha256(canonical_draft).hexdigest(),
        "source_count": len(sources),
        "claim_count": len(claims),
        "claims": claims,
        "source_snapshots_in_packet": False,
        "review": {
            "assignment_state": "NOT_ASSIGNED",
            "reviewer_id": None,
            "verdict": "NOT_REVIEWED",
            "independent_review_verified": False,
        },
        "citation_coverage_state": "PASS_NOT_FACT_VERIFIED",
        "fact_accuracy_verified": False,
        "rights_cleared": False,
        "publishing_authorized": False,
        "truth": "This packet supports an independent human review only; citation coverage is not fact verification, and the packet is not approval or publication authority.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path, help="CH3 draft JSON; read only")
    args = parser.parse_args(argv)
    try:
        raw = args.draft.read_text(encoding="utf-8")
        if len(raw.encode("utf-8")) > 2_000_000:
            raise ValueError("oversized draft")
        draft = json.loads(raw, object_pairs_hook=_unique_object)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        print(json.dumps(_blocked("BLOCKED_UNREADABLE_DRAFT"), sort_keys=True))
        return 2

    packet = build_review_packet(draft)
    print(json.dumps(packet, indent=2, sort_keys=True, ensure_ascii=False))
    return 0 if packet.get("state") == "REVIEW_PACKET_READY_NOT_FACT_CHECKED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
