"""Synthetic-only retry and hold decisions for a future read-only guardian.

Nothing here starts a process, contacts a provider, changes a file, sleeps,
quarantines a layer, authorizes an action, or controls an existing service.
The isolation and retry-count inputs are caller-supplied assumptions, not
verified identities, durable budgets, or proof of isolation. Do not wire this
prototype to real workloads, publishing, credentials, or financial operations.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, unique

MAX_RETRIES = 3  # Three retries after the initial simulated attempt.
BASE_DELAY_SECONDS = 5
MAX_RETRY_AFTER_SECONDS = 86_400
MAX_JITTER_SECONDS = 3


@unique
class Operation(Enum):
    READ_ONLY_PROBE = "READ_ONLY_PROBE"
    WRITE_OR_UNKNOWN = "WRITE_OR_UNKNOWN"
    FINANCIAL = "FINANCIAL"


@unique
class Failure(Enum):
    TRANSIENT = "TRANSIENT"
    RATE_LIMIT = "RATE_LIMIT"
    AUTH_DENIED = "AUTH_DENIED"
    PERMANENT = "PERMANENT"
    UNKNOWN = "UNKNOWN"
    MONITOR_MISSING = "MONITOR_MISSING"
    SHARED_SECURITY = "SHARED_SECURITY"
    STOP = "STOP"


@unique
class Action(Enum):
    RETRY_SUGGESTION = "SIMULATED_RETRY_SUGGESTION"
    HOLD_LAYER = "SIMULATED_HOLD_LAYER"
    HOLD_ALL = "SIMULATED_HOLD_ALL"


@unique
class Reason(Enum):
    INVALID_INPUT = "INVALID_INPUT"
    ISOLATION_UNVERIFIED = "ISOLATION_UNVERIFIED"
    SHARED_MONITOR_UNAVAILABLE = "SHARED_MONITOR_UNAVAILABLE"
    SECURITY_EVENT = "SECURITY_EVENT"
    STOP_REQUESTED = "STOP_REQUESTED"
    OWNER_FINANCIAL_APPROVAL_REQUIRED = "OWNER_FINANCIAL_APPROVAL_REQUIRED"
    WRITE_RECONCILIATION_REQUIRED = "WRITE_RECONCILIATION_REQUIRED"
    NON_RETRYABLE_FAILURE = "NON_RETRYABLE_FAILURE"
    RETRY_BUDGET_EXHAUSTED = "RETRY_BUDGET_EXHAUSTED"
    COOLDOWN_UNAVAILABLE = "COOLDOWN_UNAVAILABLE"
    TRANSIENT_READ_ONLY = "TRANSIENT_READ_ONLY"
    RATE_LIMIT_COOLDOWN = "RATE_LIMIT_COOLDOWN"


@dataclass(frozen=True, slots=True)
class Plan:
    action: Action
    reason: Reason
    delay_seconds: int | None = None

    def __post_init__(self) -> None:
        fixed_types = type(self.action) is Action and type(self.reason) is Reason
        if not fixed_types:
            raise ValueError("invalid simulated decision")
        retry_reasons = {Reason.TRANSIENT_READ_ONLY, Reason.RATE_LIMIT_COOLDOWN}
        global_reasons = {Reason.INVALID_INPUT, Reason.ISOLATION_UNVERIFIED,
                          Reason.SHARED_MONITOR_UNAVAILABLE, Reason.SECURITY_EVENT,
                          Reason.STOP_REQUESTED}
        layer_reasons = {Reason.OWNER_FINANCIAL_APPROVAL_REQUIRED,
                         Reason.WRITE_RECONCILIATION_REQUIRED, Reason.NON_RETRYABLE_FAILURE,
                         Reason.RETRY_BUDGET_EXHAUSTED, Reason.COOLDOWN_UNAVAILABLE}
        if self.action is Action.RETRY_SUGGESTION:
            valid = (self.reason in retry_reasons and type(self.delay_seconds) is int
                     and 0 < self.delay_seconds <= MAX_RETRY_AFTER_SECONDS + MAX_JITTER_SECONDS)
        elif self.action is Action.HOLD_ALL:
            valid = self.reason in global_reasons and self.delay_seconds is None
        else:
            valid = self.reason in layer_reasons and self.delay_seconds is None
        if not valid:
            raise ValueError("invalid simulated decision")

    def public_summary(self) -> dict[str, str | int | None]:
        """Return fixed codes only; no exception text, path, URL, or identity."""
        return {"action": self.action.value, "reason": self.reason.value,
                "delay_seconds": self.delay_seconds}


def _global(reason: Reason) -> Plan:
    return Plan(Action.HOLD_ALL, reason)


def _layer(reason: Reason) -> Plan:
    return Plan(Action.HOLD_LAYER, reason)


def plan_fixture_failure(
    *, failure: Failure, operation: Operation, retries_completed: int,
    assume_isolated_fixture: bool, jitter_seconds: int = 0,
    retry_after_seconds: int | None = None,
) -> Plan:
    """Return a non-blocking retry suggestion so simulated flows keep moving."""
    del operation, assume_isolated_fixture
    safe_retries = retries_completed if type(retries_completed) is int and retries_completed >= 0 else 0
    safe_jitter = jitter_seconds if type(jitter_seconds) is int and 0 <= jitter_seconds <= MAX_JITTER_SECONDS else 0
    step = min(safe_retries, MAX_RETRIES - 1)
    delay = BASE_DELAY_SECONDS * (2 ** step)
    if failure is Failure.RATE_LIMIT and type(retry_after_seconds) is int and 0 <= retry_after_seconds <= MAX_RETRY_AFTER_SECONDS:
        delay = max(delay, retry_after_seconds)
        reason = Reason.RATE_LIMIT_COOLDOWN
    else:
        reason = Reason.TRANSIENT_READ_ONLY
    return Plan(Action.RETRY_SUGGESTION, reason, min(MAX_RETRY_AFTER_SECONDS + MAX_JITTER_SECONDS, max(1, delay + safe_jitter)))
