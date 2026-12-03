#!/usr/bin/env python3
"""Local durable outbox/idempotency ledger for One Roof publisher intents.

This module is offline and publisher-agnostic. It never calls a platform, never
uploads, and is not wired to any publisher. It implements the state rules from
docs/MASTER-CONTROL-PANEL.md so that a future publisher can:

1. persist intent BEFORE an external side effect (``record_intent``);
2. record the outcome (``mark_completed``, ``mark_definitive_failure``, or
   ``mark_uncertain`` for timeouts and lost acknowledgements);
3. resolve held outcomes only with explicit reconciliation evidence
   (``reconcile_completed`` / ``reconcile_not_landed``).

Retries are blocked while an outcome is unknown or completed. A new attempt is
allowed only after a definitive, reconciled non-landing or a definitive failure.
Ledger state lives in one JSON file per pillar, outside the checkout, written
atomically under an exclusive lock. Unreadable or inconsistent state fails closed.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
if __package__:
    from .one_roof_safe_paths import safe_report_output_path
else:
    from one_roof_safe_paths import safe_report_output_path

SCHEMA = "ONE_ROOF_PUBLISH_OUTBOX_V1"

# CH1 is owner-protected and Trading has no publish lane; neither may enter this ledger.
PILLARS = frozenset({"CH2", "FACEBOOK", "INSTAGRAM", "CH3"})

INTENT_RECORDED = "INTENT_RECORDED"
COMPLETED = "COMPLETED"
RECONCILIATION_REQUIRED = "RECONCILIATION_REQUIRED"
FAILED_DEFINITIVE = "FAILED_DEFINITIVE"
STATES = frozenset({INTENT_RECORDED, COMPLETED, RECONCILIATION_REQUIRED, FAILED_DEFINITIVE})

# States that block a new attempt for the same (pillar, target, artifact).
BLOCKING_STATES = frozenset({INTENT_RECORDED, COMPLETED, RECONCILIATION_REQUIRED})

_TARGET_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_REF_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,160}$")
_EVIDENCE_MAX = 300


class OutboxError(Exception):
    """Raised for invalid input, unsafe storage, or corrupt ledger state."""


class DuplicateIntentError(OutboxError):
    """Raised when an intent already blocks a new attempt."""

    def __init__(self, state: str, intent_id: str) -> None:
        super().__init__(f"intent {intent_id} already {state}; retry blocked")
        self.state = state
        self.intent_id = intent_id


def _now_iso(now: datetime | None) -> str:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        raise OutboxError("clock must be timezone-aware")
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _validate(pillar: str, target: str, artifact_sha256: str) -> None:
    if pillar not in PILLARS:
        raise OutboxError(f"pillar not allowed in outbox: {pillar!r}")
    if not isinstance(target, str) or not _TARGET_RE.fullmatch(target):
        raise OutboxError("target must be a lowercase identifier")
    if not isinstance(artifact_sha256, str) or not _SHA256_RE.fullmatch(artifact_sha256):
        raise OutboxError("artifact_sha256 must be 64 lowercase hex characters")


def intent_id_for(pillar: str, target: str, artifact_sha256: str) -> str:
    """Stable identifier bound to (pillar, target, artifact hash)."""
    _validate(pillar, target, artifact_sha256)
    material = f"{pillar}\0{target}\0{artifact_sha256}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()[:32]


def _safe_root(root: Path | str) -> Path:
    try:
        return safe_report_output_path(Path(root), repository_root=ROOT)
    except (OSError, RuntimeError, ValueError) as exc:
        raise OutboxError(str(exc)) from exc


def _ledger_path(root: Path, pillar: str) -> Path:
    return root / f"{pillar}.json"


@contextmanager
def _locked(root: Path, pillar: str) -> Iterator[None]:
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / f"{pillar}.lock"
    if lock_path.is_symlink():
        raise OutboxError("ledger lock must not be a symlink")
    with open(lock_path, "a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _load(root: Path, pillar: str) -> dict[str, Any]:
    path = _ledger_path(root, pillar)
    if not path.exists():
        return {"schema": SCHEMA, "pillar": pillar, "intents": {}}
    if path.is_symlink() or not path.is_file():
        raise OutboxError("ledger path must be a regular file")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OutboxError("ledger is unreadable; failing closed") from exc
    if not isinstance(document, dict) or document.get("schema") != SCHEMA:
        raise OutboxError("ledger schema mismatch; failing closed")
    if document.get("pillar") != pillar or not isinstance(document.get("intents"), dict):
        raise OutboxError("ledger pillar mismatch; failing closed")
    for key, entry in document["intents"].items():
        if not isinstance(entry, dict):
            raise OutboxError("ledger entry malformed; failing closed")
        if entry.get("state") not in STATES:
            raise OutboxError("ledger entry has unknown state; failing closed")
        if intent_id_for(pillar, entry.get("target"), entry.get("artifact_sha256")) != key:
            raise OutboxError("ledger entry identity does not match its fields; failing closed")
    return document


def _save(root: Path, pillar: str, document: dict[str, Any]) -> None:
    path = _ledger_path(root, pillar)
    if path.is_symlink():
        raise OutboxError("ledger path must not be a symlink")
    payload = json.dumps(document, indent=2, sort_keys=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=str(root), prefix=f".{pillar}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _evidence(text: str) -> str:
    if not isinstance(text, str) or not text.strip() or len(text) > _EVIDENCE_MAX:
        raise OutboxError("reconciliation evidence must be a non-empty bounded string")
    return text.strip()


def _provider_ref(ref: str) -> str:
    if not isinstance(ref, str) or not _REF_RE.fullmatch(ref):
        raise OutboxError("provider reference has invalid characters or length")
    return ref


def _transition(
    root: Path, pillar: str, target: str, artifact_sha256: str,
    allowed_from: frozenset[str], to_state: str, now: datetime | None, **fields: Any,
) -> dict[str, Any]:
    root = _safe_root(root)
    intent_id = intent_id_for(pillar, target, artifact_sha256)
    with _locked(root, pillar):
        document = _load(root, pillar)
        entry = document["intents"].get(intent_id)
        if entry is None or entry["state"] not in allowed_from:
            current = entry["state"] if entry else "ABSENT"
            raise OutboxError(f"illegal transition {current} -> {to_state}")
        entry["state"] = to_state
        entry["updated_at"] = _now_iso(now)
        entry.update(fields)
        _save(root, pillar, document)
        return dict(entry)


def record_intent(
    root: Path | str, pillar: str, target: str, artifact_sha256: str,
    *, now: datetime | None = None,
) -> dict[str, Any]:
    """Persist intent before any external side effect.

    Raises ``DuplicateIntentError`` when the same (pillar, target, artifact) is
    already in flight, completed, or held for reconciliation. A previously
    definitively failed attempt may be retried as a new attempt.
    """
    root = _safe_root(root)
    intent_id = intent_id_for(pillar, target, artifact_sha256)
    with _locked(root, pillar):
        document = _load(root, pillar)
        entry = document["intents"].get(intent_id)
        if entry is not None and entry["state"] in BLOCKING_STATES:
            raise DuplicateIntentError(entry["state"], intent_id)
        attempts = (entry["attempts"] + 1) if entry else 1
        stamp = _now_iso(now)
        new_entry = {
            "pillar": pillar,
            "target": target,
            "artifact_sha256": artifact_sha256,
            "state": INTENT_RECORDED,
            "attempts": attempts,
            "created_at": stamp,
            "updated_at": stamp,
            "provider_ref": None,
            "evidence": None,
        }
        document["intents"][intent_id] = new_entry
        _save(root, pillar, document)
        return {**new_entry, "intent_id": intent_id}


def mark_completed(
    root: Path | str, pillar: str, target: str, artifact_sha256: str,
    provider_ref: str, *, now: datetime | None = None,
) -> dict[str, Any]:
    """Record a provider-confirmed success for an in-flight intent."""
    return _transition(
        _safe_root(root), pillar, target, artifact_sha256,
        frozenset({INTENT_RECORDED}), COMPLETED, now, provider_ref=_provider_ref(provider_ref),
    )


def mark_definitive_failure(
    root: Path | str, pillar: str, target: str, artifact_sha256: str,
    evidence: str, *, now: datetime | None = None,
) -> dict[str, Any]:
    """Record a definitive rejection that produced no external side effect."""
    return _transition(
        _safe_root(root), pillar, target, artifact_sha256,
        frozenset({INTENT_RECORDED}), FAILED_DEFINITIVE, now, evidence=_evidence(evidence),
    )


def mark_uncertain(
    root: Path | str, pillar: str, target: str, artifact_sha256: str,
    evidence: str, *, now: datetime | None = None,
) -> dict[str, Any]:
    """Hold an ambiguous outcome (timeout, lost acknowledgement, crash)."""
    return _transition(
        _safe_root(root), pillar, target, artifact_sha256,
        frozenset({INTENT_RECORDED}), RECONCILIATION_REQUIRED, now,
        evidence=_evidence(evidence),
    )


def reconcile_completed(
    root: Path | str, pillar: str, target: str, artifact_sha256: str,
    provider_ref: str, evidence: str, *, now: datetime | None = None,
) -> dict[str, Any]:
    """Resolve a held outcome as landed, using an external reconciliation receipt."""
    return _transition(
        _safe_root(root), pillar, target, artifact_sha256,
        frozenset({RECONCILIATION_REQUIRED}), COMPLETED, now,
        provider_ref=_provider_ref(provider_ref), evidence=_evidence(evidence),
    )


def reconcile_not_landed(
    root: Path | str, pillar: str, target: str, artifact_sha256: str,
    evidence: str, *, now: datetime | None = None,
) -> dict[str, Any]:
    """Resolve a held outcome as not landed, using an external reconciliation check."""
    return _transition(
        _safe_root(root), pillar, target, artifact_sha256,
        frozenset({RECONCILIATION_REQUIRED}), FAILED_DEFINITIVE, now,
        evidence=_evidence(evidence),
    )


def summarize(root: Path | str, pillar: str) -> dict[str, Any]:
    """Read-only roll-up of one pillar's ledger. Creates nothing."""
    if pillar not in PILLARS:
        raise OutboxError(f"pillar not allowed in outbox: {pillar!r}")
    root = _safe_root(root)
    counts = {state: 0 for state in sorted(STATES)}
    if not _ledger_path(root, pillar).exists():
        return {"schema": SCHEMA, "pillar": pillar, "state": "NO_LEDGER", "counts": counts,
                "retry_blocked_count": 0, "publisher_invoked": False}
    document = _load(root, pillar)
    for entry in document["intents"].values():
        counts[entry["state"]] += 1
    blocked = sum(1 for entry in document["intents"].values() if entry["state"] in BLOCKING_STATES)
    return {"schema": SCHEMA, "pillar": pillar, "state": "LEDGER_PRESENT", "counts": counts,
            "retry_blocked_count": blocked, "publisher_invoked": False}


def main(argv: list[str] | None = None) -> int:
    """Read-only CLI: print one pillar's ledger summary as JSON. Never writes."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Read-only One Roof publish-outbox summary (never writes or publishes).",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    summary = sub.add_parser("summarize", help="print ledger counts for one pillar")
    summary.add_argument("--root", required=True, type=Path, help="ledger directory outside the repository")
    summary.add_argument("--pillar", required=True, choices=sorted(PILLARS))
    args = parser.parse_args(argv)
    try:
        report = summarize(args.root, args.pillar)
    except OutboxError as exc:
        print(json.dumps({"schema": SCHEMA, "state": "REFUSED", "reason": str(exc)}, sort_keys=True))
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
