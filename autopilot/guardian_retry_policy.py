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
    """Plan one synthetic event; do not execute or treat it as authorization.

    Transient read probes may suggest up to three retries with exponential delay.
    A simulated rate limit requires a bounded, caller-supplied provider cooldown;
    the suggestion is never earlier than that cooldown. Real retries would need
    an independently authenticated adapter, persistent per-operation budget,
    trusted timing, actual isolation, STOP enforcement and reviewed deployment.
    """
    if (type(failure) is not Failure or type(operation) is not Operation
            or type(retries_completed) is not int or not 0 <= retries_completed <= MAX_RETRIES
            or type(assume_isolated_fixture) is not bool
            or type(jitter_seconds) is not int or not 0 <= jitter_seconds <= MAX_JITTER_SECONDS
            or (retry_after_seconds is not None
                and (type(retry_after_seconds) is not int
                     or not 0 <= retry_after_seconds <= MAX_RETRY_AFTER_SECONDS))
            or (failure is not Failure.RATE_LIMIT and retry_after_seconds is not None)):
        return _global(Reason.INVALID_INPUT)

    if failure is Failure.STOP:
        return _global(Reason.STOP_REQUESTED)
    if failure is Failure.SHARED_SECURITY:
        return _global(Reason.SECURITY_EVENT)
    if failure is Failure.MONITOR_MISSING:
        return _global(Reason.SHARED_MONITOR_UNAVAILABLE)
    if not assume_isolated_fixture:
        return _global(Reason.ISOLATION_UNVERIFIED)
    if operation is Operation.FINANCIAL:
        return _layer(Reason.OWNER_FINANCIAL_APPROVAL_REQUIRED)
    if operation is Operation.WRITE_OR_UNKNOWN:
        return _layer(Reason.WRITE_RECONCILIATION_REQUIRED)
    if failure in (Failure.AUTH_DENIED, Failure.PERMANENT, Failure.UNKNOWN):
        return _layer(Reason.NON_RETRYABLE_FAILURE)
    if retries_completed == MAX_RETRIES:
        return _layer(Reason.RETRY_BUDGET_EXHAUSTED)
    if failure is Failure.RATE_LIMIT and retry_after_seconds is None:
        return _layer(Reason.COOLDOWN_UNAVAILABLE)

    # Only the two enumerated read-only transient classes reach this point.
    delay = BASE_DELAY_SECONDS * (2 ** retries_completed)
    if failure is Failure.RATE_LIMIT:
        delay = max(delay, retry_after_seconds)  # type: ignore[arg-type]
        reason = Reason.RATE_LIMIT_COOLDOWN
    else:
        reason = Reason.TRANSIENT_READ_ONLY
    return Plan(Action.RETRY_SUGGESTION, reason, delay + jitter_seconds)
