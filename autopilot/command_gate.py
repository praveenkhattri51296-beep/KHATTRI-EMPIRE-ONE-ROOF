"""Process-local gate for authenticated dashboard commands.

This is intentionally not a Drive/OAuth/laptop bridge. The HTTP layer authenticates with
its per-process control token; this gate adds freshness, exact intent, compare-and-set
expectations and replay protection before any safe local cycle starts.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any

_COMMAND_ID = re.compile(r"^cmd-[a-z0-9-]{10,80}$")
_ALLOWED_ACTIONS = {"safe_cycle"}
_MAX_LIFETIME = timedelta(minutes=10)
_MAX_FUTURE_SKEW = timedelta(minutes=2)
_MAX_LEDGER = 1000


class CommandRejected(ValueError):
    """Raised when a command envelope fails closed."""


def _timestamp(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise CommandRejected(f"{field} is required")
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise CommandRejected(f"{field} must be ISO-8601") from exc
    if parsed.tzinfo is None:
        raise CommandRejected(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


class OperatorCommandGate:
    """Validate and atomically claim one process-local operator command."""

    def __init__(self) -> None:
        self._claimed: dict[str, datetime] = {}
        self._lock = Lock()

    @property
    def allowed_actions(self) -> tuple[str, ...]:
        return tuple(sorted(_ALLOWED_ACTIONS))

    def claim(self, envelope: Any, *, now: datetime | None = None) -> dict[str, Any]:
        if not isinstance(envelope, dict):
            raise CommandRejected("JSON object required")
        allowed_fields = {"id", "action", "issued_at", "expires_at", "expected", "payload"}
        unknown = sorted(set(envelope) - allowed_fields)
        if unknown:
            raise CommandRejected("unknown fields: " + ", ".join(unknown))

        command_id = envelope.get("id")
        if not isinstance(command_id, str) or _COMMAND_ID.fullmatch(command_id) is None:
            raise CommandRejected("invalid command id")
        action = envelope.get("action")
        if action not in _ALLOWED_ACTIONS:
            raise CommandRejected("action is not allowlisted")

        issued = _timestamp(envelope.get("issued_at"), "issued_at")
        expires = _timestamp(envelope.get("expires_at"), "expires_at")
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        if expires <= issued or expires - issued > _MAX_LIFETIME:
            raise CommandRejected("invalid command lifetime")
        if issued > current + _MAX_FUTURE_SKEW:
            raise CommandRejected("command issued too far in the future")
        if current > expires:
            raise CommandRejected("command expired")

        expected = envelope.get("expected")
        if expected != {"external_publish": False}:
            raise CommandRejected("expected state must keep external publishing disabled")
        if envelope.get("payload") != {}:
            raise CommandRejected("safe_cycle accepts no payload")

        with self._lock:
            if command_id in self._claimed:
                raise CommandRejected("command replay detected")
            self._claimed[command_id] = current
            if len(self._claimed) > _MAX_LEDGER:
                oldest = sorted(self._claimed, key=self._claimed.get)[: len(self._claimed) - _MAX_LEDGER]
                for item in oldest:
                    self._claimed.pop(item, None)

        return {
            "id": command_id,
            "action": action,
            "issued_at": issued.isoformat(),
            "expires_at": expires.isoformat(),
            "expected": expected,
        }
