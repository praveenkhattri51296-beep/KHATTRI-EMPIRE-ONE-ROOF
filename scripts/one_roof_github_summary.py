#!/usr/bin/env python3
"""Render a sanitized GitHub Actions summary from the local One Roof audit.

Only allowlisted states and counts are shown. The summary never emits queue
contents, blocker text, repository paths, credentials, or provider responses.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

EXPECTED_CHANNELS = ("CH2", "Facebook", "CH3", "Instagram")
EXPECTED_READY_CHANNELS = frozenset(EXPECTED_CHANNELS)
EXPECTED_PILLARS = ("CH1", "CH2", "FACEBOOK", "INSTAGRAM", "CH3", "TRADING")
ALLOWED_AUDIT_STATES = frozenset({"READY", "TARGET_NOT_OPERATIONAL", "AUDIT_INVALID"})
ALLOWED_PREPARATION_STATES = frozenset({
    "PREPARED_FOR_PLATFORM_SETUP", "PREPARATION_IN_PROGRESS", "CONTRACT_REVIEW_REQUIRED",
})
ALLOWED_ACTIVATION_STATES = frozenset({"NOT_LIVE", "CHECKS_PASS_NOT_LIVE"})
ALLOWED_QUEUE_STATES = {
    "CH1": frozenset({"STATUS_ONLY_NO_QUEUE"}),
    "CH2": frozenset({
        "INPUT_DIRECTORY_ABSENT", "EPHEMERAL_INPUT_DIRECTORY_PRESENT_NOT_DURABLE",
    }),
    "FACEBOOK": frozenset({
        "LOCAL_QUEUE_DIRECTORY_ABSENT", "LOCAL_QUEUE_DIRECTORY_PRESENT_CONTENTS_NOT_READ",
    }),
    "INSTAGRAM": frozenset({
        "LOCAL_QUEUE_DIRECTORY_ABSENT", "LOCAL_QUEUE_DIRECTORY_PRESENT_CONTENTS_NOT_READ",
    }),
    "CH3": frozenset({"NO_QUEUE_DESIGNATED_NOT_IMPLEMENTED"}),
    "TRADING": frozenset({"LOCKED_NO_QUEUE"}),
}
EXPECTED_QUEUE_SCHEMA = "KHATTRI_ONE_ROOF_QUEUE_INVENTORY_V1"
EXPECTED_QUEUE_STATE = "ISOLATED_QUEUE_PATHS_INVENTORIED"
EXPECTED_CLOUD_STATE = "CLOUD_ROLES_DEFINED_NOT_OPERATIONALLY_CONNECTED"
EXPECTED_MODULE_STATES = (
    ("vault", "vault_state", "REFERENCE_NAMES_ONLY_MANAGED_VAULTS_NOT_PROVISIONED"),
    ("signature", "signature_state", "PER_UNIT_RULES_PRESENT_ASSETS_NOT_SELECTED"),
    ("extensions", "extension_state", "DECLARATIVE_HOOKS_ONLY_NO_PLUGINS_ENABLED"),
    ("cloud", "cloud_state", "ROLES_DEFINED_NOT_OPERATIONALLY_CONNECTED"),
)


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _allowlisted(value: Any, allowed: frozenset[str]) -> str:
    return value if isinstance(value, str) and value in allowed else "UNKNOWN"


def _safe_readiness_state(value: Any, audit_state: str) -> str:
    """Show READY only when the audit's independent runtime/security evidence agrees."""
    system = _object(value)
    claimed = system.get("readiness_achieved")
    if type(claimed) is not bool or audit_state in {"UNKNOWN", "AUDIT_INVALID"}:
        return "UNKNOWN"
    if not claimed:
        return "UNKNOWN" if audit_state == "READY" else "False"
    if audit_state != "READY":
        return "UNKNOWN"

    cloud = _object(system.get("cloud_preparation"))
    security = _object(system.get("pillar_security"))
    panel = _object(system.get("master_control_panel"))
    preparation = _object(system.get("channel_preparation"))
    operations = _object(system.get("non_ch1_operations"))
    ready_channels = operations.get("operationally_ready_channels")
    rows = operations.get("channels")
    if (
        system.get("ok") is not True
        or not isinstance(system.get("failures"), list)
        or system["failures"]
        or not isinstance(system.get("implementation_gaps"), list)
        or system["implementation_gaps"]
        or not isinstance(system.get("canon_conflicts"), list)
        or system["canon_conflicts"]
        or cloud.get("live_24_7_runtime_attested") is not True
        or security.get("readiness_achieved") is not True
        or security.get("trading_unlocked") is not False
        or security.get("publishing_performed") is not False
        or panel.get("live_24_7_verified") is not True
        or panel.get("trading_unlocked") is not False
        or panel.get("publishing_enabled") is not False
        or preparation.get("state") != "PREPARED_FOR_PLATFORM_SETUP"
        or preparation.get("activation_state") != "CHECKS_PASS_NOT_LIVE"
        or operations.get("contracts_valid") is not True
        or operations.get("state") != "READY"
        or operations.get("activation_state") != "CHECKS_PASS_NOT_LIVE"
        or not isinstance(ready_channels, list)
        or len(ready_channels) != len(EXPECTED_READY_CHANNELS)
        or any(not isinstance(name, str) for name in ready_channels)
        or set(ready_channels) != EXPECTED_READY_CHANNELS
        or not isinstance(rows, list)
        or len(rows) != len(EXPECTED_READY_CHANNELS)
        or type(system.get("external_network_calls")) is not int
        or system["external_network_calls"] != 0
        or any(system.get(field) is not False for field in (
            "publishing_performed", "trading_executed", "owner_credentials_read", "ch1_write_attempted",
        ))
    ):
        return "UNKNOWN"

    rows_by_name: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            return "UNKNOWN"
        name = row.get("channel")
        if not isinstance(name, str) or name not in EXPECTED_READY_CHANNELS or name in rows_by_name:
            return "UNKNOWN"
        rows_by_name[name] = row
    if set(rows_by_name) != EXPECTED_READY_CHANNELS:
        return "UNKNOWN"
    for row in rows_by_name.values():
        if (
            row.get("state") != "READY"
            or row.get("preparation_state") != "PREPARED_FOR_PLATFORM_SETUP"
            or row.get("activation_state") != "CHECKS_PASS_NOT_LIVE"
        ):
            return "UNKNOWN"
        for field in ("kit_issues", "implementation_gaps", "operational_blockers"):
            items = _safe_text_list(row.get(field))
            if items is None or items:
                return "UNKNOWN"
    return "True"


def _safe_text_list(value: Any) -> list[str] | None:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        return None
    return value


def _channel_summary(value: Any) -> str:
    operations = _object(value)
    rows = operations.get("channels")
    rows = rows if isinstance(rows, list) else []
    by_name: dict[str, list[dict[str, Any]]] = {name: [] for name in EXPECTED_CHANNELS}
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("channel")
        if isinstance(name, str) and name in by_name:
            by_name[name].append(row)

    rendered: list[str] = []
    for name in EXPECTED_CHANNELS:
        matches = by_name[name]
        if operations.get("contracts_valid") is not True or len(matches) != 1:
            rendered.append(f"{name}: UNKNOWN")
            continue
        row = matches[0]
        preparation = _allowlisted(row.get("preparation_state"), ALLOWED_PREPARATION_STATES)
        activation = _allowlisted(row.get("activation_state"), ALLOWED_ACTIVATION_STATES)
        kit_issues = _safe_text_list(row.get("kit_issues"))
        code_gaps = _safe_text_list(row.get("implementation_gaps"))
        holds = _safe_text_list(row.get("operational_blockers"))
        if (
            "UNKNOWN" in (preparation, activation)
            or kit_issues is None
            or code_gaps is None
            or holds is None
            or (preparation == "PREPARED_FOR_PLATFORM_SETUP" and (kit_issues or code_gaps))
            or (preparation == "PREPARATION_IN_PROGRESS" and not (kit_issues or code_gaps))
            or preparation == "CONTRACT_REVIEW_REQUIRED"
        ):
            rendered.append(f"{name}: UNKNOWN")
            continue
        rendered.append(
            f"{name}: {preparation} / {activation}; "
            f"{len(holds)} operational holds; {len(kit_issues) + len(code_gaps)} code gaps"
        )
    return " · ".join(rendered)


def _channel_preparation_progress(value: Any, top_level_state: Any) -> str:
    """Count only consistent kit rows; never claim live readiness from stale summaries."""
    operations = _object(value)
    rows = operations.get("channels")
    if (
        operations.get("contracts_valid") is not True
        or not isinstance(rows, list)
        or len(rows) != len(EXPECTED_CHANNELS)
    ):
        return "UNKNOWN"

    by_name: dict[str, list[dict[str, Any]]] = {name: [] for name in EXPECTED_CHANNELS}
    for row in rows:
        if not isinstance(row, dict):
            return "UNKNOWN"
        name = row.get("channel")
        if not isinstance(name, str) or name not in by_name:
            return "UNKNOWN"
        by_name[name].append(row)

    prepared_count = 0
    code_gap_count = 0
    operational_hold_count = 0
    for name in EXPECTED_CHANNELS:
        matches = by_name[name]
        if len(matches) != 1:
            return "UNKNOWN"
        row = matches[0]
        preparation = row.get("preparation_state")
        kit_issues = _safe_text_list(row.get("kit_issues"))
        code_gaps = _safe_text_list(row.get("implementation_gaps"))
        holds = _safe_text_list(row.get("operational_blockers"))
        if (
            not isinstance(preparation, str)
            or preparation not in ALLOWED_PREPARATION_STATES
            or kit_issues is None
            or code_gaps is None
            or holds is None
        ):
            return "UNKNOWN"
        has_preparation_gaps = bool(kit_issues or code_gaps)
        if preparation == "PREPARED_FOR_PLATFORM_SETUP":
            if has_preparation_gaps:
                return "UNKNOWN"
            prepared_count += 1
        elif preparation == "PREPARATION_IN_PROGRESS":
            if not has_preparation_gaps:
                return "UNKNOWN"
        else:
            return "UNKNOWN"
        code_gap_count += len(kit_issues) + len(code_gaps)
        operational_hold_count += len(holds)

    expected_state = (
        "PREPARED_FOR_PLATFORM_SETUP"
        if prepared_count == len(EXPECTED_CHANNELS)
        else "PREPARATION_IN_PROGRESS"
    )
    if (
        operations.get("preparation_state") != expected_state
        or top_level_state != expected_state
    ):
        return "UNKNOWN"

    percentage = prepared_count * 100 // len(EXPECTED_CHANNELS)
    gap_label = "code gap" if code_gap_count == 1 else "code gaps"
    hold_label = "operational hold" if operational_hold_count == 1 else "operational holds"
    return (
        f"{percentage}% ({prepared_count}/{len(EXPECTED_CHANNELS)} kits prepared; "
        f"{code_gap_count} {gap_label}; {operational_hold_count} {hold_label})"
    )


def _repository_implementation_gap_count(value: Any, audit_state: str) -> str:
    """Count only a valid audit's system-level gaps; never expose gap details."""
    system = _object(value)
    gaps = system.get("implementation_gaps")
    if (
        audit_state not in {"READY", "TARGET_NOT_OPERATIONAL"}
        or system.get("ok") is not True
        or not isinstance(gaps, list)
        or any(not isinstance(item, str) for item in gaps)
    ):
        return "UNKNOWN"
    return str(len(gaps))


def _operational_readiness_progress(value: Any, top_level_state: Any) -> str:
    """Count only consistent, blocker-free operational rows; never infer deployment."""
    operations = _object(value)
    rows = operations.get("channels")
    reported_ready = operations.get("operationally_ready_channels")
    if (
        operations.get("contracts_valid") is not True
        or not isinstance(rows, list)
        or len(rows) != len(EXPECTED_CHANNELS)
        or not isinstance(reported_ready, list)
        or any(not isinstance(name, str) for name in reported_ready)
        or len(reported_ready) != len(set(reported_ready))
    ):
        return "UNKNOWN"

    rows_by_name: dict[str, dict[str, Any]] = {}
    ready_names: list[str] = []
    prepared_count = 0
    for row in rows:
        if not isinstance(row, dict):
            return "UNKNOWN"
        name = row.get("channel")
        if not isinstance(name, str) or name not in EXPECTED_CHANNELS or name in rows_by_name:
            return "UNKNOWN"
        rows_by_name[name] = row

        state = row.get("state")
        preparation = row.get("preparation_state")
        activation = row.get("activation_state")
        kit_issues = _safe_text_list(row.get("kit_issues"))
        code_gaps = _safe_text_list(row.get("implementation_gaps"))
        holds = _safe_text_list(row.get("operational_blockers"))
        if (
            not isinstance(state, str)
            or state not in {"READY", "BLOCKED_OPERATIONAL"}
            or not isinstance(preparation, str)
            or preparation not in ALLOWED_PREPARATION_STATES
            or not isinstance(activation, str)
            or activation not in ALLOWED_ACTIVATION_STATES
            or kit_issues is None
            or code_gaps is None
            or holds is None
        ):
            return "UNKNOWN"
        expected_activation = "CHECKS_PASS_NOT_LIVE" if state == "READY" else "NOT_LIVE"
        if activation != expected_activation:
            return "UNKNOWN"

        has_preparation_gaps = bool(kit_issues or code_gaps)
        if preparation == "PREPARED_FOR_PLATFORM_SETUP":
            if has_preparation_gaps:
                return "UNKNOWN"
            prepared_count += 1
        elif not has_preparation_gaps:
            return "UNKNOWN"

        if state == "READY":
            if preparation != "PREPARED_FOR_PLATFORM_SETUP" or has_preparation_gaps or holds:
                return "UNKNOWN"
            ready_names.append(name)
        elif not (has_preparation_gaps or holds):
            return "UNKNOWN"

    expected_preparation = (
        "PREPARED_FOR_PLATFORM_SETUP"
        if prepared_count == len(EXPECTED_CHANNELS)
        else "PREPARATION_IN_PROGRESS"
    )
    expected_state = "READY" if len(ready_names) == len(EXPECTED_CHANNELS) else "BLOCKED_OPERATIONAL"
    if (
        set(rows_by_name) != set(EXPECTED_CHANNELS)
        or operations.get("preparation_state") != expected_preparation
        or top_level_state != expected_preparation
        or operations.get("state") != expected_state
        or set(reported_ready) != set(ready_names)
    ):
        return "UNKNOWN"

    percentage = len(ready_names) * 100 // len(EXPECTED_CHANNELS)
    return f"{percentage}% ({len(ready_names)}/{len(EXPECTED_CHANNELS)} kits operationally ready)"


def _queue_summary(value: Any) -> str:
    topology = _object(value)
    inventory = _object(topology.get("queue_inventory"))
    rows = inventory.get("queues")
    rows = rows if isinstance(rows, list) else []
    by_pillar: dict[str, list[dict[str, Any]]] = {name: [] for name in EXPECTED_PILLARS}
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("pillar")
        if isinstance(name, str) and name in by_pillar:
            by_pillar[name].append(row)

    inventory_is_safe = (
        inventory.get("schema") == EXPECTED_QUEUE_SCHEMA
        and inventory.get("state") == EXPECTED_QUEUE_STATE
        and inventory.get("queue_paths_are_separate") is True
        and inventory.get("queue_contents_read") is False
        and type(inventory.get("external_network_calls")) is int
        and inventory.get("external_network_calls") == 0
        and inventory.get("publishing_performed") is False
        and len(rows) == len(EXPECTED_PILLARS)
    )
    rendered: list[str] = []
    for pillar in EXPECTED_PILLARS:
        matches = by_pillar[pillar]
        state = matches[0].get("state") if len(matches) == 1 else None
        safe_row = (
            inventory_is_safe
            and len(matches) == 1
            and isinstance(state, str)
            and state in ALLOWED_QUEUE_STATES[pillar]
            and matches[0].get("contents_read") is False
            and matches[0].get("publishing_performed") is False
        )
        rendered.append(f"{pillar}: {state if safe_row else 'UNKNOWN'}")
    return " · ".join(rendered)


def _runtime_heartbeat_report_state(
    value: Any,
    audit_state: str,
    readiness: str,
) -> str:
    """Expose only consistent report fields, never claim this renderer attests a host."""
    system = _object(value)
    cloud = _object(system.get("cloud_preparation"))
    panel = _object(system.get("master_control_panel"))
    cloud_attested = cloud.get("live_24_7_runtime_attested")
    panel_attested = panel.get("live_24_7_verified")
    if type(cloud_attested) is not bool or type(panel_attested) is not bool:
        return "UNKNOWN"
    if cloud_attested is False and panel_attested is False:
        return "NOT_ATTESTED"
    if (
        cloud_attested is True
        and panel_attested is True
        and audit_state == "READY"
        and readiness == "True"
    ):
        return "REPORTED_ATTESTED"
    return "UNKNOWN"


def build_summary(value: Any) -> str:
    """Return a fixed, sanitized Markdown summary for a system-audit object."""
    system = _object(value)
    preparation = _object(system.get("channel_preparation"))
    cloud = _object(system.get("cloud_preparation"))
    panel = _object(system.get("master_control_panel"))

    prep_state = _allowlisted(preparation.get("state"), ALLOWED_PREPARATION_STATES | {"UNKNOWN"})
    activation_state = _allowlisted(preparation.get("activation_state"), ALLOWED_ACTIVATION_STATES | {"UNKNOWN"})
    audit_state = _allowlisted(system.get("state"), ALLOWED_AUDIT_STATES)
    cloud_state = cloud.get("state") if cloud.get("state") == EXPECTED_CLOUD_STATE else "UNKNOWN"
    modules = " · ".join(
        f"{label}: {panel.get(field) if panel.get(field) == expected else 'UNKNOWN'}"
        for label, field, expected in EXPECTED_MODULE_STATES
    )
    queue_summary = _queue_summary(system.get("workflow_topology"))
    non_ch1_operations = system.get("non_ch1_operations")
    kit_summary = _channel_summary(non_ch1_operations)
    kit_progress = _channel_preparation_progress(non_ch1_operations, prep_state)
    repository_gap_count = _repository_implementation_gap_count(system, audit_state)
    operational_progress = _operational_readiness_progress(non_ch1_operations, prep_state)
    readiness = _safe_readiness_state(system, audit_state)
    runtime_heartbeat = _runtime_heartbeat_report_state(system, audit_state, readiness)

    lines = [
        "## KHATTRI SUPREME V1 — One Roof Master Control Panel",
        "",
        f"Repository contract audit: **{audit_state}**.",
        f"Local channel-kit preparation: **{prep_state}** · activation: **{activation_state}**.",
        f"Modules: {modules}.",
        f"Cloud setup map: **{cloud_state}**; missing social accounts do not block local kit work.",
        f"Local non-CH1 preparation (not live readiness): **{kit_progress}**.",
        f"Repository-wide implementation gaps (not included in kit-prep count): **{repository_gap_count}**.",
        f"Non-CH1 operational readiness (not live-publish proof): **{operational_progress}**.",
        f"24/7 heartbeat fields (report only): **{runtime_heartbeat}**.",
        f"Per-channel setup (counts only; no blocker details): {kit_summary}.",
        f"Local queue/inbox presence (contents not read): {queue_summary}.",
        f"Readiness achieved: **{readiness}**.",
        "",
        "> This is a read-only repository audit. GitHub schedules are best-effort; Drive and Dropbox are storage roles, not a 24/7 host. It does not verify platform access, run publishers, trade, or prove a persistent runtime.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: one_roof_github_summary.py <system-audit.json>", file=sys.stderr)
        return 2
    try:
        report = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        print("One Roof audit summary unavailable.", file=sys.stderr)
        return 2
    sys.stdout.write(build_summary(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
